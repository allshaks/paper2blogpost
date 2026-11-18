#!/usr/bin/env python3
"""Export posts as self-contained, JavaScript-free HTML files for reading on a phone.

A post normally needs JavaScript: MathJax draws the math in the browser, and figures sit
next to the page in figures/. The iPhone Files app previews HTML without running scripts,
so a plain copy would show raw $LaTeX$ and broken images. This script typesets each post's
math ahead of time with MathJax under Node.js (phone_render.js — same delimiters and SVG
output as the page itself), then makes the page static and standalone:

  * math becomes inline SVG, drawn by the same MathJax 3 the desktop page uses;
  * figures are embedded as data: URIs (one file per post, works offline);
  * scripts are removed, and anything that only appears via JavaScript (the scroll-reveal
    fade-in) is forced visible; the chat / Ask / Define UI is dropped;
  * citations and cross-references (which jump via JavaScript) become plain #id links, and
    their popups are pre-built: a tap opens one as a sheet at the bottom of the screen
    (a hidden radio button + CSS, since the Files preview runs no JavaScript and has no
    hover), with a "Jump" link and a ✕.

Default output is an iCloud Drive folder, so the files show up in the iPhone's Files app:
  ~/Library/Mobile Documents/com~apple~CloudDocs/paper2blogpost/<post-name>.html

Needs Node.js. The first run installs MathJax's Node package plus the jsdom HTML parser
(mathjax-full@3 + jsdom, ~60 MB) into ~/.paper2blogpost/tools/.

Usage:
  python3 scripts/export_phone.py --all                 # every post in the central store
  python3 scripts/export_phone.py <post-name-or-folder>  # one or more posts
  options: --out DIR, --root DIR, --force (re-export even if up to date)
"""
import argparse
import base64
import mimetypes
import os
import re
import json
import shutil
import subprocess
import sys
from pathlib import Path

POSTS_ROOT = Path.home() / ".paper2blogpost" / "posts"
ICLOUD_OUT = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "paper2blogpost"

TOOLS = Path.home() / ".paper2blogpost" / "tools"
RENDER_JS = Path(__file__).resolve().parent / "phone_render.js"

# Appended to <head>: show what JS would have revealed, hide what only works with JS.
STATIC_CSS = """<style id="p2b-static">
section.reveal{opacity:1 !important; transform:none !important}
li[id^="ref-"]{overflow-wrap:anywhere}
:target{scroll-margin-top:24px}
.p2b-pop{display:none; position:fixed; z-index:60; left:50%; transform:translateX(-50%);
  bottom:calc(10px + env(safe-area-inset-bottom)); width:min(560px, calc(100vw - 20px));
  max-height:55vh; overflow:auto; -webkit-overflow-scrolling:touch; box-sizing:border-box;
  background:var(--surface); color:var(--ink); border:1px solid var(--rule); border-radius:14px;
  box-shadow:var(--shadow); padding:12px 14px; font-size:15px; line-height:1.5}
.p2b-r{display:none}
.p2b-r:checked + .p2b-pop{display:block}
label.cite{color:var(--link); font-family:var(--sans); font-size:.78em; font-weight:600; cursor:pointer;
  vertical-align:super; line-height:0; border-radius:4px; background:var(--link-soft); padding:1px 4px}
label.xref{color:var(--accent); font-family:var(--sans); font-weight:600; cursor:pointer;
  border-bottom:1px dotted var(--accent)}
.p2b-pop-head{display:flex; justify-content:space-between; align-items:flex-start; gap:8px}
.p2b-close{font-family:var(--sans); color:var(--ink-faint); cursor:pointer; padding:0 4px 6px 12px;
  font-size:16px; line-height:1}
.p2b-pop-foot{margin-top:10px; text-align:right}
.p2b-jump{font-family:var(--sans); font-size:13px; font-weight:600; color:var(--link); text-decoration:none}
.p2b-pop-label{font-family:var(--sans); font-size:11px; font-weight:700; text-transform:uppercase;
  letter-spacing:.06em; color:var(--accent); margin-bottom:6px}
.p2b-pop-inner{max-width:100%; overflow-x:auto}
.p2b-pop-inner img{max-width:100%; height:auto; border-radius:8px; display:block}
.p2b-pop-inner p{margin:0 0 8px}

mjx-container.p2b-wide{display:inline-block; max-width:100%; overflow-x:auto; overflow-y:hidden;
  vertical-align:middle; padding:2px 0}
#chat, #chat-launch, #sel-bubble, #rwpop, #defpop, #refpop, #xpop, #threadpop, #controls, #progress,
#home-link, #toc-show{display:none !important}
</style>"""


def ensure_mathjax():
    """Return the node binary, installing mathjax-full into ~/.paper2blogpost/tools once."""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node:
        raise SystemExit("Node.js is required (it draws the math). Install it, e.g. `brew install node`.")
    if not all((TOOLS / "node_modules" / m).is_dir() for m in ("mathjax-full", "jsdom")):
        if not npm:
            raise SystemExit("npm is required to install MathJax's Node package.")
        print(f"  one-time setup: installing mathjax-full@3 + jsdom into {TOOLS} …")
        TOOLS.mkdir(parents=True, exist_ok=True)
        subprocess.run([npm, "install", "--prefix", str(TOOLS), "mathjax-full@3", "jsdom",
                        "--no-audit", "--no-fund", "--silent"], check=True)
    return node


def typeset(node, html):
    """Pre-render the page's math to inline SVG. Returns (html, stats)."""
    r = subprocess.run([node, str(RENDER_JS)], input=html, capture_output=True, text=True,
                       timeout=300, env={**os.environ, "NODE_PATH": str(TOOLS / "node_modules")})
    if r.returncode != 0:
        err = [l for l in (r.stderr or "").splitlines() if re.match(r"\w*Error\b", l)]
        raise RuntimeError("MathJax failed: " + (err[0] if err else (r.stderr or "").strip()[-300:]))
    return r.stdout, json.loads(r.stderr.strip().splitlines()[-1])


def strip_scripts(html):
    # No scripts in a static copy (the Files preview won't run them anyway). Removed BEFORE
    # typesetting, so MathJax never sees the $ signs inside JavaScript code.
    html = re.sub(r"<script\b[^>]*>.*?</script\s*>", "", html, flags=re.S | re.I)
    return re.sub(r"<script\b[^>]*/>", "", html, flags=re.I)


def link_references(html):
    """The page links the URLs in its reference list with JavaScript; do it statically."""
    def li(m):
        parts = re.split(r"(<[^>]+>)", m.group(0))      # only touch text, never inside a tag
        in_a = False
        for i, t in enumerate(parts):
            if t.startswith("<"):
                in_a = (in_a or t.lower().startswith("<a ")) and not t.lower().startswith("</a")
            elif not in_a:
                parts[i] = re.sub(r"(https?://[^\s<]+?)([.,;)]?)(?=\s|$)",
                                  r'<a href="\1">\1</a>\2', t)
        return "".join(parts)
    return re.sub(r'<li id="ref-[^"]*".*?</li>', li, html, flags=re.S)


def static_links(html):
    """Citations ([12]) and cross-refs (Figure 3, Theorem 1, eq. 4 …) are <a data-ref> /
    <a data-target> with no href — the page jumps with JavaScript. Give each a plain #id
    href, so they jump without it. Only for targets that exist, so nothing links nowhere."""
    ids = set(re.findall(r'\sid="([^"]+)"', html))

    def add_href(m):
        tag, target = m.group(0), m.group(2)
        if "href=" in tag or target not in ids:
            return tag
        return tag[:-1] + f' href="#{target}">'
    return re.sub(r'<a\b[^>]*?\sdata-(ref|target)="([^"]+)"[^>]*>', add_href, html)


def embed_figures(html, post):
    def inline(m):
        src = m.group(2)
        if re.match(r"(?i)(data:|https?:|//)", src):
            return m.group(0)
        f = (post / src).resolve()
        try:
            f.relative_to(post.resolve())
        except ValueError:
            return m.group(0)
        if not f.is_file():
            return m.group(0)
        mime = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        data = base64.b64encode(f.read_bytes()).decode()
        return f'{m.group(1)}data:{mime};base64,{data}{m.group(3)}'

    html = re.sub(r'(<img\b[^>]*?\ssrc=")([^"]+)(")', inline, html, flags=re.I)
    html = re.sub(r"</head>", STATIC_CSS + "\n</head>", html, count=1, flags=re.I)
    if not html.lstrip().lower().startswith("<!doctype"):
        html = "<!DOCTYPE html>\n" + html
    return html


def check(html, stats):
    """Return a list of problems that mean the export didn't render properly."""
    problems = []
    if stats.get("errors"):
        problems.append(f"{stats['errors']} formula(s) failed to typeset")
    body = re.sub(r"<(svg|style|code|pre)\b.*?</\1>", "", html, flags=re.S | re.I)
    if re.search(r"\$\$|\\\(|\\\[", body):
        problems.append("untypeset math left in the page")
    if re.search(r'<img\b[^>]*\ssrc="(?!data:|https?:)', html, flags=re.I):
        problems.append("a figure could not be embedded")
    return problems


def resolve_posts(args):
    if args.all:
        return sorted(p for p in args.root.iterdir() if (p / "index.html").is_file())
    out = []
    for name in args.posts:
        p = Path(name).expanduser()
        p = p if p.is_dir() else args.root / name.strip("/")
        if not (p / "index.html").is_file():
            raise SystemExit(f"Not a post (no index.html): {name}")
        out.append(p)
    return out


def main():
    ap = argparse.ArgumentParser(description="Export posts as standalone, script-free HTML for phones.")
    ap.add_argument("posts", nargs="*", help="post names (in --root) or post folders")
    ap.add_argument("--all", action="store_true", help="export every post under --root")
    ap.add_argument("--root", type=Path, default=POSTS_ROOT, help=f"posts root (default {POSTS_ROOT})")
    ap.add_argument("--out", type=Path, default=ICLOUD_OUT, help="output folder (default: iCloud Drive/paper2blogpost)")
    ap.add_argument("--force", action="store_true", help="re-export even if the copy is up to date")
    args = ap.parse_args()
    if not args.all and not args.posts:
        ap.error("name one or more posts, or pass --all")

    posts = resolve_posts(args)
    node = ensure_mathjax()
    args.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for post in posts:
        index, dest = post / "index.html", args.out / f"{post.name}.html"
        if not args.force and dest.exists() and dest.stat().st_mtime >= index.stat().st_mtime:
            print(f"  up to date  {post.name}")
            continue
        try:
            html, stats = typeset(node, strip_scripts(index.read_text(encoding="utf-8")))
            html = embed_figures(static_links(link_references(html)), post)
        except Exception as e:
            failed += 1
            print(f"  FAILED      {post.name}: {e}")
            continue
        problems = check(html, stats)
        if problems:
            failed += 1
            print(f"  FAILED      {post.name}: " + "; ".join(problems))
            continue
        tmp = dest.with_suffix(".tmp")
        tmp.write_text(html, encoding="utf-8")
        tmp.replace(dest)
        print(f"  exported    {post.name}  ({stats['math']} formulas, {stats.get('popups', 0)} popups, {dest.stat().st_size / 1e6:.1f} MB)")
    print(f"→ {args.out}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
