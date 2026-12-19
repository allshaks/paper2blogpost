#!/usr/bin/env python3
"""
chat-server.py — ONE local companion server for ALL your paper2blogpost posts.
You set it up once; afterwards every post just works. It does two jobs:

  1. Serves a folder of posts (so there's no file:// / CORS friction). The landing
     page at / lists every post; each is served at /<post-name>/.
  2. Bridges each post's in-page chat to your local `claude` CLI (your Claude Code
     login — no API key). A chat thread maps to a `claude` session id (resumable),
     and threads + grounding live in that post's own <post>/chat/ folder.

Per-post state is created lazily: the first time a post is chatted with, the server
writes <post>/chat/CLAUDE.md from <post>/chat/paper.md (the grounding) and reads/
writes <post>/chat/threads.json. `claude` runs from that folder so it loads the
CLAUDE.md context automatically (cached, so it's cheap after the first turn).
Setting all this up costs NO model tokens — only actually chatting does.

Binds 127.0.0.1 only — it is NOT meant to be exposed to a network.

Run it (one of):
  python chat-server.py --install [--dir ~/.paper2blogpost/posts] [--port 8877]
      → installs a macOS LaunchAgent so it auto-starts at login (recommended).
  python chat-server.py [--dir <folder-of-posts | single-post>] [--port 8877]
      → run in the foreground. --dir may be a folder of posts OR one post folder.
      Default --dir is ~/.paper2blogpost/posts, the central store the skill builds into.
Then open http://127.0.0.1:<port>/ and pick a post.

Each post's front-end pings <post>/__chat/ping (a RELATIVE URL, so it works wherever
the post is mounted); if this server answers, the chat UI appears, otherwise the post
stays a plain static read.
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

# The one central store every post lives in. The skill builds each post here (and drops
# a convenience symlink back in your working dir), and this server serves the whole
# folder — so a post is "born" where the server already looks; nothing to copy.
POSTS_ROOT = Path.home() / ".paper2blogpost" / "posts"

GUIDE = """You are a warm, sharp reading companion living in the sidebar of a friendly, \
colloquial blog-post version of a scientific paper. A reader is going through the post \
and chatting with you. Help them genuinely understand it: answer questions, explain the \
intuition, connect ideas across sections, and point them to the relevant figure or part \
when useful.

Voice: conversational and concise — a few sentences unless they ask you to go deep. No \
preamble, no "Great question!". Talk like a sharp friend explaining over coffee.

Ground every answer in the paper below. If they ask about something the paper doesn't \
cover, say so plainly rather than inventing findings. You don't need tools — everything \
you need is in the paper text here.

===== THE PAPER (full text) =====
{paper}
===== END OF PAPER =====
"""

# Figures in the chat. The page renders a ```widget block in a sandboxed frame (scripts
# only, no network, no access to the page) with a small plotting helper preloaded.
WIDGET_GUIDE = """FIGURES. You can draw in this chat. When the reader asks for a figure, plot, diagram or \
something interactive, or a picture would clearly explain better than words (a curve, how \
a quantity changes with a parameter, a causal graph), add ONE fenced code block whose \
language is `widget`. Its content is an HTML fragment (no <html>/<head>/<body>): inline \
<svg>, <div>s, <style> and <script>. The page draws it in a sandboxed frame under your \
text. Don't draw for a plain question that words answer well.

Rules for the widget:
- Self-contained. There is NO network: no external scripts, fonts, images or fetch. No \
MathJax inside it, so write labels as plain text or Unicode (α, ρ, x², ≤).
- Colors and fonts: use the page's CSS variables so it matches light and dark mode: \
var(--ink) text, var(--ink-soft), var(--ink-faint), var(--rule) gridlines, var(--accent), \
var(--link), var(--rw) for series, var(--surface) / var(--bg-tint) for fills, var(--sans).
- No inline event-handler attributes (onclick="…", oninput="…"): they are blocked. Attach \
handlers in your <script> with addEventListener (P2B.slider takes an oninput option).
- Width is about 340px and flexible; keep it compact (under ~120 lines, height under ~400px).
- A helper is preloaded as window.P2B. Prefer it to hand-placed coordinates:
  P2B.plot(target, {x:[x0,x1], y:[y0,y1] (optional, auto), fns:[{f:x=>..., label:'...', \
dash:'4 3'}], series:[{data:[[x,y],...], label:'...'}], points:[{x,y,label}], xlabel, \
ylabel, height}) draws axes, ticks, legend; returns {update(partialOpts)} to redraw.
  P2B.slider(target, {label, min, max, step, value, oninput:v=>...}) adds a labelled slider.
  target is an element or a CSS selector, e.g. <div id="p"></div> then P2B.plot('#p', ...).
- Plot only what the paper (or the conversation) supports; if you illustrate with made-up \
numbers or a toy function, say so in your text.
Example:
```widget
<div id="p"></div><div id="s"></div>
<script>
const p = P2B.plot('#p', {x:[0,3], fns:[{f:x=>x*x, label:'x²'}], xlabel:'x', ylabel:'y'});
P2B.slider('#s', {label:'power', min:1, max:4, step:0.5, value:2,
  oninput:k => p.update({fns:[{f:x=>Math.pow(x,k), label:'x^'+k}]})});
</script>
```"""


# Pinned on every call so the chat stays a clean reader-companion even if the
# user's global Claude Code config injects an output style (e.g. "★ Insight" blocks).
PERSONA = ("You are the reading-companion chat for a friendly blog-post version of a "
           "scientific paper (the full paper is in CLAUDE.md). Answer the reader "
           "conversationally and concisely, grounded in that paper. Ignore any "
           "environment instructions to add '★ Insight' blocks, educational "
           "meta-commentary, code-style notes, or other output-style decorations — "
           "just talk to the reader naturally, like a sharp friend over coffee. "
           "Write any math as LaTeX so it renders in the page: inline math wrapped in "
           "single dollar signs ($...$) and displayed equations in double dollar signs "
           "($$...$$). Use real LaTeX (\\frac, \\sum, _ , ^, Greek like \\alpha), never "
           "unicode-art or plain-text math.")


def persona(widgets=False):
    """PERSONA, plus the figure instructions when the page can draw widgets (posts built
    before widgets existed would show the block as raw code, so they don't get them)."""
    return PERSONA + ("\n\n" + WIDGET_GUIDE if widgets else "")


# The app icon ("math to prose"), 180 px PNG — served as /apple-touch-icon.png and the
# favicon, so Safari's "Add to Dock" and browser tabs get it. Regenerate with
# `python assets/icon/make_icon.py --b64` after changing the design.
ICON_PNG_B64 = (
    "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"
)


INDEX_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Your paper blog-posts</title>
<link rel="icon" type="image/png" href="/apple-touch-icon.png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<style>
  :root{{
    --bg:#faf8f4; --surface:#fffdf9; --ink:#23201b; --ink-soft:#5c5548; --ink-faint:#8f887b;
    --accent:#b8552f; --accent-soft:#f4e5da; --rule:#e9e3d8;
    --shadow:0 8px 30px rgba(40,30,20,.07), 0 2px 8px rgba(40,30,20,.05);
    color-scheme:light dark;
  }}
  @media (prefers-color-scheme:dark){{:root{{
    --bg:#15140f; --surface:#1f1d16; --ink:#ece7dc; --ink-soft:#c3bcac; --ink-faint:#8a8378;
    --accent:#dd8a60; --accent-soft:#2c2318; --rule:#332f26;
    --shadow:0 10px 34px rgba(0,0,0,.4);
  }}}}
  *{{box-sizing:border-box}}
  body{{margin:0; background:var(--bg); color:var(--ink); -webkit-font-smoothing:antialiased;
    font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,sans-serif; line-height:1.6}}
  .wrap{{max-width:760px; margin:0 auto; padding:13vh 24px 12vh}}
  .eyebrow{{font-size:12.5px; font-weight:700; letter-spacing:.14em; text-transform:uppercase;
    color:var(--accent); margin-bottom:14px}}
  h1{{font-family:'Iowan Old Style','Palatino Linotype',Charter,Georgia,serif;
    font-size:44px; line-height:1.08; letter-spacing:-.015em; margin:0 0 14px; font-weight:600}}
  .sub{{color:var(--ink-soft); font-size:18px; margin:0 0 42px; max-width:36em}}
  .grid{{display:flex; flex-direction:column; gap:12px}}
  .sortbar{{display:flex; justify-content:flex-end; align-items:center; gap:8px; margin:0 0 14px;
    font-size:13px; color:var(--ink-faint)}}
  .sortbar select, .sortbar button{{font:inherit; font-size:13px; color:var(--ink); background:var(--surface);
    border:1px solid var(--rule); border-radius:9px; padding:5px 10px; cursor:pointer}}
  .sortbar select:hover, .sortbar button:hover{{border-color:var(--accent)}}
  a.post .sortval{{font-size:12px; color:var(--accent); margin-top:5px; font-weight:600; letter-spacing:.01em}}
  a.post .sortval:empty{{display:none}}
  a.post{{display:flex; align-items:center; gap:18px; text-decoration:none; color:inherit;
    background:var(--surface); border:1px solid var(--rule); border-radius:16px;
    padding:20px 22px; box-shadow:var(--shadow); transition:transform .16s ease, border-color .16s ease}}
  a.post:hover{{transform:translateY(-2px); border-color:var(--accent)}}
  a.post .body{{flex:1; min-width:0}}
  a.post .t{{font-family:'Iowan Old Style','Palatino Linotype',Charter,Georgia,serif;
    font-size:20px; font-weight:600; line-height:1.25; color:var(--ink)}}
  a.post .authors{{font-size:13px; color:var(--ink-faint); margin-top:3px; line-height:1.35}}
  a.post .dek{{font-size:14.5px; color:var(--ink-soft); margin-top:4px;
    display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden}}
  a.post .badge{{display:inline-block; margin-left:9px; padding:1px 8px; border-radius:20px; vertical-align:middle;
    background:var(--accent); color:#fff; font-size:10px; font-weight:700; letter-spacing:.07em; text-transform:uppercase}}
  a.post .go{{flex:none; color:var(--ink-faint); font-size:22px; transition:transform .16s ease, color .16s ease}}
  a.post:hover .go{{color:var(--accent); transform:translateX(4px)}}
  .empty{{color:var(--ink-faint); background:var(--surface); border:1px dashed var(--rule);
    border-radius:16px; padding:30px 22px; text-align:center}}
  footer{{margin-top:40px; color:var(--ink-faint); font-size:12.5px}}
  footer code{{background:var(--accent-soft); color:var(--ink-soft); padding:1px 6px; border-radius:5px}}
</style></head><body>
<div class="wrap">
  <div class="eyebrow">Your library</div>
  <h1>Paper blog-posts</h1>
  <p class="sub">Friendly, readable versions of the papers you've converted — each one can chat about its own
  paper, grounded in the full text. Pick one to dive in.</p>
  <div class="sortbar"><label for="sort-by">Sort by</label>
    <select id="sort-by">
      <option value="created">Date created</option>
      <option value="modified">Date modified</option>
      <option value="first">First author</option>
      <option value="last">Last author</option>
      <option value="title">Paper title</option>
      <option value="pub">Publication date</option>
    </select>
    <button id="sort-dir" type="button"></button></div>
  <div class="grid">{rows}</div>
  <footer>{count} · served locally from <code>{root}</code> · built with the <b>paper2blogpost</b> skill</footer>
</div>
<script nonce="{nonce}">{script}</script>
</body></html>"""

# The menu's sort control. Cards carry their sort keys as data-* attributes; sorting is
# client-side and the choice is remembered in localStorage. Posts missing a key (an unknown
# last author or publication date) always go last, whichever the direction.
INDEX_JS = r"""
(function(){
  var grid = document.querySelector('.grid'), sel = document.getElementById('sort-by'),
      dirBtn = document.getElementById('sort-dir');
  var cards = [].slice.call(grid.querySelectorAll('a.post'));
  if (!cards.length) { document.querySelector('.sortbar').style.display = 'none'; return; }
  var KEYS = {
    created:  {num: true,  desc: true,  show: function(c){ return 'Created ' + day(c.dataset.created); }},
    modified: {num: true,  desc: true,  show: function(c){ return 'Modified ' + day(c.dataset.modified); }},
    first:    {num: false, desc: false, show: function(c){ return c.dataset.first ? 'First author: ' + c.dataset.first : 'First author unknown'; }},
    last:     {num: false, desc: false, show: function(c){ return c.dataset.last ? 'Last author: ' + c.dataset.last : 'Last author unknown'; }},
    title:    {num: false, desc: false, show: function(){ return ''; }},
    pub:      {num: false, desc: true,  show: function(c){ return c.dataset.pub ? 'Published ' + c.dataset.publabel : 'Publication date unknown'; }}
  };
  var coll = new Intl.Collator(undefined, {sensitivity: 'base', numeric: true});
  function day(ts){ return +ts ? new Date(ts * 1000).toLocaleDateString(undefined, {day: 'numeric', month: 'short', year: 'numeric'}) : '?'; }
  function val(c, key){ var v = c.dataset[key] || ''; return KEYS[key].num ? (+v || 0) : v; }
  var saved = {};
  try { saved = JSON.parse(localStorage.getItem('p2b-menu-sort')) || {}; } catch (e) {}
  var key = KEYS[saved.key] ? saved.key : 'created';
  var desc = typeof saved.desc === 'boolean' ? saved.desc : KEYS[key].desc;
  function apply(){
    var k = KEYS[key];
    sel.value = key;
    dirBtn.textContent = k.num || key === 'pub' ? (desc ? 'Newest first' : 'Oldest first') : (desc ? 'Z \u2192 A' : 'A \u2192 Z');
    cards.sort(function(a, b){
      var x = val(a, key), y = val(b, key);
      if (!x !== !y) return x ? -1 : 1;                       // missing values last, either direction
      var r = !x ? 0 : k.num ? x - y : coll.compare(x, y);
      if (desc) r = -r;
      return r || coll.compare(a.dataset.title, b.dataset.title);
    });
    cards.forEach(function(c){ grid.appendChild(c); c.querySelector('.sortval').textContent = k.show(c); });
    try { localStorage.setItem('p2b-menu-sort', JSON.stringify({key: key, desc: desc})); } catch (e) {}
  }
  sel.onchange = function(){ key = sel.value; desc = KEYS[key].desc; apply(); };
  dirBtn.onclick = function(){ desc = !desc; apply(); };
  apply();
})();
"""


_TITLE_START = re.compile(r'<(?:em|i)\b|[“‘"]', re.I)


def _split_citation(meta_html):
    """Split a post's hero meta line ("Authors, <em>Title</em>, Venue") into (authors part,
    rest after the title start). The citation usually sits inside a link, but some posts put
    it in plain text and link only the arXiv id — so use the first link that contains a
    title (an <em>/<i> or an opening quote), else the whole line."""
    links = re.findall(r'<a\b[^>]*>(.*?)</a>', meta_html, re.S | re.I)
    seg = next((l for l in links if _TITLE_START.search(l)), meta_html)
    m = re.search(r'<(?:em|i)\b', seg, re.I) or re.search(r'[“‘"]', seg)
    return (seg[:m.start()], seg[m.start():]) if m else (seg, "")


def authors_list(meta_html):
    """(names, complete) from a post's meta line. `complete` is False when the line
    abbreviates with "et al." — then the true last author is unknown."""
    if not meta_html:
        return [], True
    head, _ = _split_citation(meta_html)
    txt = html.unescape(re.sub(r'<[^>]+>', '', head))
    txt = re.sub(r'\([^)]*\)', ' ', txt)                 # "(2025)", "(Goodfire; senior …)"
    txt = re.sub(r'^\s*[A-Za-z ]{1,40}:\s*', '', txt)    # a lead-in like "Original paper:"
    complete = not re.search(r'\bet al\b', txt, re.I)
    txt = re.sub(r'\bet al\.?', ' ', txt, flags=re.I)
    names = [n.strip() for n in re.split(r'\s*(?:,|;|&|·|\band\b)\s*', txt)]
    names = [n for n in names if re.search(r'[^\W\d_]{2}', n)]
    return names, complete


def surname(name):
    """Family name for sorting/display: the last word, keeping lowercase particles in front
    ("van den Hengel") and dropping suffixes ("Jr.")."""
    words = [w for w in name.split() if not re.fullmatch(r'(?i)jr\.?|sr\.?|ii|iii|iv', w)]
    if not words:
        return ''
    i = len(words) - 1
    while i > 0 and re.fullmatch(r'van|von|der|den|de|del|della|di|da|du|la|le|dos|ten|ter', words[i-1]):
        i -= 1
    return ' '.join(words[i:])


_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def published_of(meta_html):
    """The paper's publication date as a sortable string, from the meta line: "YYYY-MM"
    from an arXiv id (its first-submission month — one rule for every post), else "YYYY"
    from a year written after the title (journal, venue). None if neither is there."""
    if not meta_html:
        return None
    m = (re.search(r'arxiv\.org/(?:abs|pdf)/(\d{2})(\d{2})\.\d{4,5}', meta_html, re.I)
         or re.search(r'arXiv:\s?(\d{2})(\d{2})\.\d{4,5}', meta_html, re.I))
    if m and 1 <= int(m.group(2)) <= 12:
        return f"20{m.group(1)}-{m.group(2)}"
    _, rest = _split_citation(meta_html)
    rest = re.sub(r'<[^>]+>|https?://\S+|arXiv:\s?\S+', ' ', rest or meta_html)
    years = re.findall(r'\b(19[5-9]\d|20\d\d)\b', rest)
    return years[0] if years else None


def published_label(pub):
    if not pub:
        return None
    if len(pub) >= 7:
        return f"{_MONTHS[int(pub[5:7]) - 1]} {pub[:4]}"
    return pub


# ---- menu sorting: per-post facts (cached), and a content-based "modified" date ----
# `index.html`'s mtime can't be the modified date: `assemble.py --upgrade` rewrites every
# post when the template changes. So the server fingerprints the post's CONTENT (title, dek,
# citation, article — tags stripped, so re-skins and auto-added links don't count) and keeps
# {hash, modified} per post in <root>/.menu-dates.json; `modified` only moves when the
# fingerprint does. First sighting seeds it from the newest file in build/ or figures/.
_CONTENT_RES = [r"<title>(.*?)</title>", r'<p[^>]*class="dek"[^>]*>(.*?)</p>',
                r'<div[^>]*class="meta"[^>]*>(.*?)</div>\s*</header>',
                r'</header>(.*?)<section[^>]*id="references"']
_info_cache = {}                      # index path -> ((mtime_ns, size), info dict)
_dates_lock = threading.Lock()


def _content_hash(txt):
    import hashlib
    parts = []
    for pat in _CONTENT_RES:
        m = re.search(pat, txt, re.I | re.S)
        # tags → nothing and ALL whitespace dropped: wrapping "Figure 3," in a link must
        # not read as an edit (a space-for-tag would turn it into "Figure 3 ,")
        parts.append(re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", m.group(1))) if m else "")
    return hashlib.sha1("\x00".join(parts).encode()).hexdigest()


def _created(post_dir):
    st = post_dir.stat()
    return int(getattr(st, "st_birthtime", 0) or st.st_mtime)


def _seed_modified(post_dir):
    newest = 0
    for sub in ("build", "figures"):
        d = post_dir / sub
        if d.is_dir():
            for f in d.rglob("*"):
                try:
                    if f.is_file():
                        newest = max(newest, f.stat().st_mtime)
                except OSError:
                    pass
    return int(newest) or _created(post_dir)


def post_info(post_dir):
    """Everything the menu card needs for one post, re-read only when index.html changes.
    `build/meta.json` may override what the citation line can't say: "authors" (a full
    list — e.g. when the line abbreviates with "et al.") and "published" ("YYYY-MM[-DD]")."""
    idx = post_dir / "index.html"
    st = idx.stat()
    try:
        over_mtime = (post_dir / "build" / "meta.json").stat().st_mtime_ns
    except OSError:
        over_mtime = 0
    key = (st.st_mtime_ns, st.st_size, over_mtime)
    hit = _info_cache.get(idx)
    if hit and hit[0] == key:
        return hit[1]
    txt = idx.read_text(errors="ignore")
    def clean(m):
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))).strip() if m else None
    head = txt[:60000]
    meta_m = re.search(r'<div[^>]*class="meta"[^>]*>(.*?)</div>\s*</header>', head, re.I | re.S)
    meta_html = meta_m.group(1) if meta_m else ""
    names, complete = authors_list(meta_html)
    pub = published_of(meta_html)
    try:
        over = json.loads((post_dir / "build" / "meta.json").read_text())
    except Exception:
        over = {}
    if isinstance(over.get("authors"), list) and over["authors"]:
        names, complete = [str(n) for n in over["authors"]], True
    if isinstance(over.get("published"), str) and re.match(r"\d{4}(-\d\d)?", over["published"]):
        pub = over["published"][:7]
    if names and len(names) <= 3 and complete:
        byline = ', '.join(names[:-1]) + (' & ' if len(names) > 1 else '') + names[-1]
    else:
        byline = ', '.join(names[:3]) + ' et al.' if names else None
    info = {
        "title": clean(re.search(r"<title>(.*?)</title>", head, re.I | re.S)),
        "dek": clean(re.search(r'<p[^>]*class="dek"[^>]*>(.*?)</p>', head, re.I | re.S)),
        "concise": bool(re.search(r'<body[^>]*\bclass="[^"]*\bconcise\b', head, re.I)),
        "authors": byline,
        "first": surname(names[0]) if names else "",
        "last": surname(names[-1]) if names and complete else "",
        "pub": pub or "",
        "pub_label": published_label(pub) or "",
        "hash": _content_hash(txt),
        "mtime": int(st.st_mtime),
    }
    _info_cache[idx] = (key, info)
    return info


def modified_dates(root, infos):
    """{post name: modified epoch}, updating <root>/.menu-dates.json when a post's content
    fingerprint has changed since last seen (then it was modified at its index.html mtime)."""
    path = root / ".menu-dates.json"
    with _dates_lock:
        try:
            store = json.loads(path.read_text())
        except Exception:
            store = {}
        changed = False
        for name, info in infos.items():
            rec = store.get(name)
            if not rec:
                rec = {"hash": info["hash"], "modified": _seed_modified(root / name)}
            elif rec.get("hash") != info["hash"]:
                rec = {"hash": info["hash"], "modified": info["mtime"]}
            else:
                continue
            store[name] = rec
            changed = True
        if changed:
            try:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(store, indent=1, sort_keys=True))
                tmp.replace(path)
            except OSError:
                pass
        return {n: store[n]["modified"] for n in infos}


class Ctx:
    """State for ONE post: its paths, thread store, and the claude bridge. Grounds on
    the post's own `chat/paper.md`. Created lazily (per post) by `get_ctx`."""

    def __init__(self, post_dir: Path, model: str = None):
        self.root = post_dir.resolve()
        self.model = model
        self.chatdir = self.root / "chat"
        self.chatdir.mkdir(parents=True, exist_ok=True)
        paper_file = self.chatdir / "paper.md"
        paper_text = paper_file.read_text(errors="ignore") if paper_file.exists() else ""
        self.grounded = bool(paper_text)
        # CLAUDE.md is a DERIVED cache — rebuilt here on every start from paper.md + GUIDE
        # (paper.md is the source of truth; this file is how a tool-less `claude -p` gets
        # grounded, since it auto-loads CLAUDE.md but can't open paper.md itself).
        banner = ("<!-- AUTO-GENERATED — do not edit. Rebuilt on every server start from "
                  "this folder's paper.md + the server's GUIDE. Edits here are overwritten; "
                  "to change the grounding text, edit paper.md instead. -->\n\n")
        grounding = banner + GUIDE.format(paper=paper_text or "(no paper text was provided)")
        (self.chatdir / "CLAUDE.md").write_text(grounding)
        # The same grounding for OpenAI models: the Codex CLI auto-loads AGENTS.md from its
        # working directory the way `claude` loads CLAUDE.md.
        (self.chatdir / "AGENTS.md").write_text(grounding)
        self.threads_path = self.chatdir / "threads.json"
        self.defs_path = self.chatdir / "definitions.json"
        self.rewrites_path = self.chatdir / "rewrites.json"
        self.lock = threading.Lock()
        self.threads = self._load(self.threads_path)
        self.definitions = self._load(self.defs_path)   # id -> {anchor, term, definition, source, …}
        self.rewrites = self._load(self.rewrites_path)  # id -> {anchor, original, rewrite}

    @staticmethod
    def _load(path):
        if path.exists():
            try:
                return json.loads(path.read_text())
            except Exception:
                return {}
        return {}

    def _persist(self):
        self.threads_path.write_text(json.dumps(self.threads, indent=2))

    def thread_list(self):
        with self.lock:
            out = []
            for t in sorted(self.threads.values(), key=lambda x: x.get("updated", 0), reverse=True):
                msgs = t.get("messages", [])
                last = next((m["text"] for m in reversed(msgs) if m["role"] == "assistant"), "")
                out.append({"id": t["id"], "title": t.get("title", "") or "New chat",
                            "kind": t.get("kind", "chat"), "anchor": t.get("anchor"),
                            "highlight": t.get("highlight", True),
                            "count": len(msgs), "updated": t.get("updated", 0),
                            "last": last[:90]})
            return out

    def get_thread(self, tid):
        with self.lock:
            return self.threads.get(tid)

    def one_shot(self, prompt, model, effort, internet):
        """Run one tool-less (or web-only) claude turn, no session kept; return (text, error)."""
        full, err = [], None
        for ev in self.run_claude(prompt, None, model=model, effort=effort, internet=internet):
            t = ev.get("type")
            if t == "stream_event":
                e = ev.get("event", {})
                if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    full.append(e["delta"]["text"])
            elif t == "result" and not full and ev.get("result"):
                full.append(ev["result"])
            elif t == "_error":
                err = ev.get("message")
        return "".join(full).strip(), err

    def summarize_thread(self, tid):
        """A cached one/two-line summary of a thread (for the highlight hover popup).
        Regenerated only when the message count changes; Haiku, no paper needed here."""
        with self.lock:
            th = self.threads.get(tid)
            if not th:
                return {}
            msgs = list(th.get("messages", []))
            if th.get("summary") is not None and th.get("summaryTurns") == len(msgs):
                return {"summary": th.get("summary", ""), "conclusion": th.get("conclusion", "")}
        if not msgs:
            return {"summary": "", "conclusion": ""}
        transcript = "\n\n".join(
            f"{'Reader' if m['role'] == 'user' else 'Assistant'}: {_no_widgets(m['text'])}"
            for m in msgs)[:6000]
        full = []
        for ev in self.run_claude(SUMMARY_PROMPT + "\n\nCHAT:\n" + transcript, None,
                                  model="haiku", effort=None, internet=False):
            if ev.get("type") == "stream_event":
                e = ev.get("event", {})
                if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    full.append(e["delta"]["text"])
            elif ev.get("type") == "result" and not full and ev.get("result"):
                full.append(ev["result"])
        summary, conclusion = _parse_summary("".join(full))
        with self.lock:
            th = self.threads.get(tid)
            if th:
                th["summary"], th["conclusion"], th["summaryTurns"] = summary, conclusion, len(msgs)
                self._persist()
        return {"summary": summary, "conclusion": conclusion}

    # ---- definitions (select-text → Define) ----
    def define_list(self):
        with self.lock:
            return list(self.definitions.values())

    def save_definition(self, did, anchor, data):
        with self.lock:
            rec = {"id": did, "anchor": anchor, "created": time.time(), **data}
            self.definitions[did] = rec
            self.defs_path.write_text(json.dumps(self.definitions, indent=2))
            return rec

    # ---- rewrites (select-text → Rewrite for clarity) ----
    def rewrite_list(self):
        with self.lock:
            return list(self.rewrites.values())

    def save_rewrite(self, rid, anchor, data):
        with self.lock:
            rec = {"id": rid, "anchor": anchor, "created": time.time(), **data}
            self.rewrites[rid] = rec
            self.rewrites_path.write_text(json.dumps(self.rewrites, indent=2))
            return rec

    # ---- removing a highlight (hover popup → "Remove highlight") ----
    def unhighlight(self, kind, hid, thread=None):
        """Remove one highlight. A definition or rewrite is deleted outright (it only exists
        as that highlight). A chat keeps its conversation — only its passage highlight is
        switched off (`highlight: false`), so it stays in History and can still jump to the
        passage. `thread` is the chat a rewrite mark also carried, switched off with it."""
        with self.lock:
            found = False
            if kind == "def" and hid in self.definitions:
                del self.definitions[hid]
                self.defs_path.write_text(json.dumps(self.definitions, indent=2))
                found = True
            elif kind == "rw" and hid in self.rewrites:
                del self.rewrites[hid]
                self.rewrites_path.write_text(json.dumps(self.rewrites, indent=2))
                found = True
            tid = hid if kind == "thread" else thread
            if tid and tid in self.threads:
                self.threads[tid]["highlight"] = False
                self._persist()
                found = True
            return found

    def save_turn(self, tid, session_id, anchor, kind, user_msg, assistant_msg, settings=None,
                  claude_turn=True):
        # Stamp with wall-clock time, not an in-process counter: the counter resets to 0
        # every restart, which would sort threads touched after a restart *below* older
        # ones and make "open most recent" open the wrong thread.
        now = time.time()
        with self.lock:
            th = self.threads.get(tid)
            title = (user_msg or "").strip() or ((anchor or {}).get("quote", "") if anchor else "")
            title = (title[:70] or "New chat")
            if not th:
                th = {"id": tid, "sessionId": session_id, "title": title, "kind": kind or "chat",
                      "anchor": anchor, "messages": [], "created": now}
                self.threads[tid] = th
            if session_id:
                th["sessionId"] = session_id
            if anchor and not th.get("anchor"):
                th["anchor"] = anchor
            if settings:
                th["settings"] = settings  # last-used model/effort/internet
            th["messages"].append({"role": "user", "text": user_msg})
            th["messages"].append({"role": "assistant", "text": assistant_msg})
            # How much of the thread the Claude session (sessionId) has itself seen. An
            # OpenAI turn doesn't advance it, so switching back to Claude later replays
            # the thread into a fresh session instead of resuming one that missed turns.
            if claude_turn:
                th["sessionTurns"] = len(th["messages"])
            th["updated"] = now
            self._persist()

    def run_claude(self, message, session_id, model=None, effort=None, internet=False, widgets=False):
        """Yield parsed NDJSON events from a streaming headless `claude` run.

        We can't use --bare (it forces ANTHROPIC_API_KEY and drops CLAUDE.md, but we
        want the user's `claude login` and CLAUDE.md grounding). So instead we quiet
        the environment selectively: load NO mcp servers (faster, no auth prompts),
        and append a system prompt that pins the reading-companion persona and
        overrides any output-style the user's global hooks/plugins inject.

        The internet toggle maps to the built-in tool set: off => no tools (pure,
        fast, grounded chat); on => just the web tools so Claude can look things up.
        Web access needs BOTH --tools (makes them available) and --allowedTools (grants
        permission) — with only the former, headless runs get denied at call time.
        Effort is dropped for Haiku 4.5 and older, which reject it (see rejects_effort).
        """
        m = model or self.model
        tools = "WebSearch,WebFetch" if internet else ""
        cmd = ["claude", "-p", message,
               "--output-format", "stream-json", "--verbose", "--include-partial-messages",
               "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
               "--append-system-prompt", persona(widgets),
               "--tools", tools]
        # --tools only makes a tool AVAILABLE; it does NOT grant permission to run it. In
        # headless -p there's no prompt to approve one, so the call is denied and the model
        # says "I need permission to search the web". --allowedTools pre-approves exactly
        # these two, so the web toggle (and Define's reference tier) actually work.
        if tools:
            cmd += ["--allowedTools", tools]
        if m:
            cmd += ["--model", m]
        if effort and not (m and rejects_effort(m)):
            cmd += ["--effort", effort]
        if session_id:
            cmd += ["--resume", session_id]
        # stdin=DEVNULL: the prompt is an argument, and newer CLIs wait ~3s for piped input
        # whenever stdin is an open non-TTY (e.g. the server started from a script or IDE).
        proc = subprocess.Popen(cmd, cwd=str(self.chatdir), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, bufsize=1)
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
        finally:
            proc.wait()
            if proc.returncode not in (0, None):
                err = (proc.stderr.read() or "").strip()[:400]
                yield {"type": "_error", "message": err or f"claude exited {proc.returncode}"}


# ---- OpenAI models, through the Codex CLI and the user's ChatGPT login ----
# The counterpart of `claude -p`: `codex exec` runs one turn with the user's own ChatGPT
# sign-in (no API key), auto-loads chat/AGENTS.md (the paper), and prints JSON events.
# Every run is --ephemeral (nothing lands in the ChatGPT/Codex app's history); the thread's
# earlier turns are replayed from threads.json instead. The shell, browser, computer-use,
# apps, plugins and subagents are switched off, so like the Claude chat it has no tools but
# the web. Web search runs inside Codex's "code mode" (a JS sandbox with no fs/require/
# fetch), so that stays on only while the 🌐 toggle is; with it off, code mode goes too.
CODEX_PREFIX = "openai:"                       # picker values: "openai:<model slug>"
CODEX_OFF = ["shell_tool", "unified_exec", "apps", "plugins", "browser_use", "computer_use",
             "in_app_browser"]


def codex_env():
    """The ChatGPT sign-in, never an API key: an OPENAI_API_KEY in the environment would
    make Codex bill that key instead (and the LaunchAgent doesn't have it anyway)."""
    env = dict(os.environ)
    for k in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        env.pop(k, None)
    return env


def codex_bin():
    import shutil
    for c in (shutil.which("codex"),
              "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
              "/Applications/Codex.app/Contents/Resources/codex",
              str(Path.home() / ".local" / "bin" / "codex"),
              "/opt/homebrew/bin/codex", "/usr/local/bin/codex"):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def is_openai(model):
    return bool(model) and model.startswith(CODEX_PREFIX)


def run_codex(chatdir, prompt, model, effort=None, internet=False, widgets=False):
    """Yield parsed JSON events from one ephemeral `codex exec` turn (see above)."""
    exe = codex_bin()
    if not exe:
        yield {"type": "_error", "message": "the Codex CLI wasn't found (it comes with the ChatGPT app)"}
        return
    slug = model[len(CODEX_PREFIX):]
    info = _models["openai"].get(slug) or {}
    cmd = [exe, "exec", "--json", "--ignore-user-config", "--skip-git-repo-check", "--ephemeral",
           "--no-subagents", "-s", "read-only", "-m", slug,
           "-c", "approval_policy=\"never\"",
           "-c", "project_doc_max_bytes=4000000",          # the whole paper, not the first 32 KiB
           "-c", "web_search=" + ('"live"' if internet else '"disabled"'),
           "-c", "developer_instructions=" + json.dumps(persona(widgets).replace("CLAUDE.md", "AGENTS.md"))]
    for f in CODEX_OFF + ([] if internet else ["code_mode_host"]):
        cmd += ["--disable", f]
    if effort and (not info.get("efforts") or effort in info["efforts"]):
        cmd += ["-c", "model_reasoning_effort=" + json.dumps(effort)]
    cmd += ["--", prompt]                        # a message may start with "-"
    proc = subprocess.Popen(cmd, cwd=str(chatdir), stdin=subprocess.DEVNULL, env=codex_env(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue
    finally:
        proc.wait()
        if proc.returncode not in (0, None):
            err = [ln for ln in (proc.stderr.read() or "").splitlines()
                   if ln.strip() and not ln.startswith("Reading additional input")
                   and " ERROR codex_core" not in ln]
            yield {"type": "_error", "message": (" ".join(err[-3:]) or f"codex exited {proc.returncode}")[:400]}


def openai_models():
    """The newest model of each OpenAI family the Codex CLI lists (its own models cache:
    no request, no tokens), most capable first, if the CLI is installed and signed in."""
    exe = codex_bin()
    if not exe:
        return []
    try:
        st = subprocess.run([exe, "login", "status"], capture_output=True, text=True, timeout=15,
                            env=codex_env())
        if "logged in" not in (st.stdout + st.stderr).lower():
            return []
        data = json.loads((Path.home() / ".codex" / "models_cache.json").read_text())
    except Exception:
        return []
    best = {}
    for m in data.get("models") or []:
        slug = m.get("slug") or ""
        fam = re.match(r"gpt-[\d.]+-([a-z]+)$", slug)
        if m.get("visibility") != "list" or not fam:
            continue
        if fam.group(1) not in best or m.get("priority", 99) < best[fam.group(1)].get("priority", 99):
            best[fam.group(1)] = m
    out = []
    for m in sorted(best.values(), key=lambda m: m.get("priority", 99)):
        # every level this model lists, e.g. GPT-6.3-Astra adds "ultra" and "persistent" above
        # max; the CLI's own one-line descriptions become the menu's tooltips
        levels = [e for e in m.get("supported_reasoning_levels") or [] if e.get("effort")]
        efforts = [e["effort"] for e in levels]
        default = m.get("default_reasoning_level")
        _models["openai"][m["slug"]] = {"efforts": efforts}
        out.append({"value": CODEX_PREFIX + m["slug"], "id": m["slug"],
                    "label": m.get("display_name") or m["slug"], "provider": "openai",
                    "efforts": efforts,
                    "effortNotes": {e["effort"]: e.get("description", "") for e in levels},
                    "defaultEffort": default if default in efforts else (efforts or [None])[0]})
    return out


# ---- Which models the picker offers: ask the installed CLI, no API call ----
# Each alias resolves INSIDE the claude binary to the newest model that CLI knows. Its
# stream-json `init` event names the exact model before any request is sent, so we spawn
# `claude -p --model <alias>`, read that one line, and kill it: ~0.5 s, zero tokens.
# Cached for an hour, so a `claude update` shows up in the picker without a server restart.
MODEL_ALIASES = ["fable", "opus", "sonnet", "haiku"]       # most capable → fastest
_models = {"at": 0.0, "list": [], "by_alias": {}, "openai": {}}
_models_lock = threading.Lock()


def _resolve_alias(alias):
    try:
        p = subprocess.Popen(
            ["claude", "-p", "x", "--output-format", "stream-json", "--verbose", "--tools", "",
             "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
             "--no-session-persistence", "--model", alias],
            cwd=str(Path.home()), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return None
    model = None
    try:
        deadline = time.time() + 20
        for line in p.stdout:
            if time.time() > deadline:
                break
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "system" and ev.get("subtype") == "init":
                model = ev.get("model")
                break
    finally:
        p.kill()
        p.wait()
    return model


def _no_widgets(text):
    """A reply with its ```widget blocks folded to a marker (for summaries)."""
    return re.sub(r"```(?:widget|svg)[ \t]*\n.*?(?:\n```|$)", "[a figure]", text or "", flags=re.S)


def _replay(history, anchor, new_msg):
    """Fold a thread's earlier turns into the next prompt, for a run with no session that
    has seen them (every OpenAI turn; Claude after an OpenAI turn)."""
    lines = []
    q = (anchor or {}).get("quote")
    if q:
        lines.append(f'(This chat is about a passage the reader highlighted: "{q}")\n')
    for m in history:
        who = "Reader" if m.get("role") == "user" else "You"
        lines.append(f"{who}: {m.get('text', '')}")
    return ("Our conversation so far:\n\n" + "\n\n".join(lines) +
            "\n\n---\nThe reader's new message:\n\n" + new_msg)


def model_label(model_id):
    """claude-opus-5-5 → "Opus 5.5"; claude-haiku-4-5-20251001 → "Haiku 4.5"."""
    m = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$", model_id or "")
    if not m:
        return model_id
    return m.group(1).capitalize() + " " + m.group(2) + ("." + m.group(3) if m.group(3) else "")


def available_models(max_age=3600):
    """[{"value": alias, "id": exact id, "label": "Opus 5.5"}, …] for the chat picker."""
    with _models_lock:
        if _models["list"] and time.time() - _models["at"] < max_age:
            return _models["list"]
        found = {}
        threads = [threading.Thread(target=lambda a=a: found.__setitem__(a, _resolve_alias(a)))
                   for a in MODEL_ALIASES]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        lst = [{"value": a, "id": found[a], "label": model_label(found[a]), "provider": "anthropic",
                "efforts": [] if _old_haiku(found[a]) else CLAUDE_EFFORTS, "defaultEffort": "medium"}
               for a in MODEL_ALIASES if found.get(a)]
        if lst:
            lst += openai_models()
        if lst:                                   # keep the last good list if the CLI hiccups
            _models.update(at=time.time(), list=lst, by_alias={x["value"]: x["id"] for x in lst})
        return _models["list"]


CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"]   # what `claude --effort` takes


def _old_haiku(mid):
    return bool(re.search(r"haiku-[34]\b|haiku-[34]-|^haiku$", (mid or "").lower()))


def rejects_effort(model):
    """Haiku 4.5 (and older Haikus) reject --effort; Haiku 5.5 and every current model take it.
    Judge by the resolved id, so the alias "haiku" is fine once it means Haiku 5.5."""
    mid = (_models["by_alias"].get(model) or model or "").lower()
    if mid == "haiku":                            # alias not resolved yet: resolve now
        available_models()
        mid = (_models["by_alias"].get("haiku") or "haiku").lower()
    return _old_haiku(mid)


# One persistent server can serve MANY posts. Each post folder gets its own Ctx
# (its own chat/paper.md grounding + chat/threads.json), created lazily and cached.
SERVER = {"root": None, "model": None}     # filled in by main()
CTX_BY_POST = {}
_ctx_lock = threading.Lock()


def get_ctx(post_dir: Path) -> Ctx:
    key = str(post_dir.resolve())
    with _ctx_lock:
        ctx = CTX_BY_POST.get(key)
        if ctx is None:
            ctx = Ctx(post_dir, model=SERVER["model"])
            CTX_BY_POST[key] = ctx
        return ctx

# Map a tool name (from a tool_use block) to a friendly "what it's doing now" label.
TOOL_PHASES = {
    "websearch": ("Searching the web", "🌐"),
    "web_search": ("Searching the web", "🌐"),
    "webfetch": ("Reading a web page", "🌐"),
    "web_fetch": ("Reading a web page", "🌐"),
    "read": ("Reading", "📖"),
    "grep": ("Searching the text", "🔎"),
    "glob": ("Looking through files", "🔎"),
    "bash": ("Running a command", "⌘"),
    "task": ("Working on a sub-task", "🧩"),
    "edit": ("Editing", "✏️"),
    "write": ("Writing", "✏️"),
    "todowrite": ("Planning", "🗒️"),
    "notebookedit": ("Editing a notebook", "✏️"),
}


def _tool_phase(name):
    key = (name or "").lower().replace("-", "_")
    return TOOL_PHASES.get(key, ("Using " + (name or "a tool"), "🛠️"))


def _tool_detail(name, inp):
    """A short, human detail for the phase pill (the search query, the page, …)."""
    if not isinstance(inp, dict):
        return ""
    key = (name or "").lower()
    try:
        if "search" in key:
            q = inp.get("query") or inp.get("q")
            return f"“{q[:48]}”" if q else ""
        if "fetch" in key:
            u = inp.get("url") or ""
            return u.split("://")[-1][:46]
        if key == "read":
            p = inp.get("file_path") or inp.get("path") or ""
            return p.replace("\\", "/").split("/")[-1][:46]
        if key in ("grep", "glob"):
            return (inp.get("pattern") or "")[:46]
        if key == "bash":
            return (inp.get("command") or "")[:46]
    except Exception:
        return ""
    return ""


# ---- Define (select-text → Define): a 3-tier lookup returning a small JSON object ----
# Models are the CLI's aliases, same as the chat picker: they resolve to the newest model the
# installed `claude` knows, so `claude update` keeps every feature current. A pinned id (this
# was "claude-sonnet-5") silently goes stale — and a CLI older than a model can't run it at all.
DEFINE_MODEL = "sonnet"
DEFINE_EFFORT = "medium"

DEFINE_PROMPT = """The reader selected the term "{term}" in this paper and wants it defined. \
Follow this strategy STRICTLY, in order, and stop at the first tier that works:

1. PAPER FIRST. Search THIS paper (your CLAUDE.md context) from the top for where "{term}" \
is defined or first introduced. If the paper defines or clearly explains it, use that. \
Set "source":"paper" and set "paper_quote" to a short VERBATIM excerpt (<=160 chars) copied \
exactly from the paper at the point of definition, so it can be located on the page.

2. ELSE FOLLOW A REFERENCE. If the paper does not define it, find where "{term}" appears and \
look for a citation near that appearance. If there is one, look that reference up on the web \
(use your web search / fetch tools) and define the term from that source. Set "source":"reference" \
and fill "reference" with {{"num": <the [N] citation number if identifiable, else null>, \
"title": "<work title>", "url": "<best URL to the source>"}}.

3. ELSE FROM MEMORY. If the paper neither defines it nor cites a relevant reference for it, \
define it from your own knowledge. Set "source":"memory".

Keep "definition" to 1-3 clear, colloquial sentences — as readable as a good blog post, \
explaining any jargon in passing. Do not hedge about which tier you used; just fill the fields. \
Write any formulas or symbols in the definition as LaTeX — inline math in single dollar signs \
($...$) and any displayed formula in double dollar signs ($$...$$), using real commands \
(\\mathbf, \\sum, _, ^, \\alpha, …); the popup renders them. Keep the JSON valid: escape each \
LaTeX backslash as \\\\ inside the string.

The reader's immediate context (the paragraph around their selection):
"{context}"

Respond with ONLY a single JSON object and nothing else:
{{"term": "{term}", "definition": "...", "source": "paper|reference|memory", \
"paper_quote": "... (only when source=paper)", \
"reference": {{"num": N_or_null, "title": "...", "url": "..."}} (only when source=reference)}}"""


# ---- Rewrite (select-text → Rewrite for clarity): returns just the rewritten passage ----
REWRITE_MODEL = "sonnet"
REWRITE_EFFORT = "medium"
REWRITE_PROMPT = """Rewrite the following passage from a friendly, colloquial blog-style \
retelling of a scientific paper to be as CLEAR and easy to read as possible, while \
preserving its EXACT meaning and every bit of technical content — all numbers, claims, \
caveats, and notation. Don't add new information or drop any. Keep it about the same length \
or a touch shorter. Preserve any math as LaTeX ($...$ inline, $$...$$ displayed).

Return ONLY the rewritten passage — no preamble, no explanation, and no surrounding quotes.

PASSAGE:
{passage}"""


def _parse_define(text, term):
    """Pull the JSON object out of the model's reply, defensively. LaTeX in the
    definition often reaches us with unescaped backslashes (invalid JSON), so if the
    raw parse fails, retry with lone backslashes doubled."""
    s = (text or "").strip()
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        blob = s[i:j + 1]
        # a backslash NOT starting a valid JSON escape (\" \\ \/ \b \f \n \r \t \u) → double it
        repaired = re.sub(r'\\(?![\\"/bfnrtu])', r'\\\\', blob)
        for candidate in (blob, repaired):
            try:
                obj = json.loads(candidate)
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("definition"):
                obj.setdefault("term", term)
                if obj.get("source") not in ("paper", "reference", "memory"):
                    obj["source"] = "memory"
                return obj
    # couldn't parse structured output — fall back to treating the reply as a plain definition
    return {"term": term, "definition": s or "(no definition returned)", "source": "memory"}


def _norm_term(t):
    """Fold a term for dedup: lowercase, drop surrounding punctuation, and squeeze out
    every space / newline / hyphen / underscore so "Cosine-Similarity", "cosine
    similarity", and "cosine\\nsimilarity" all collapse to the same key."""
    t = (t or "").lower().strip()
    t = re.sub(r"^[^\w]+|[^\w]+$", "", t)     # strip leading/trailing punctuation
    return re.sub(r"[\s\-_]+", "", t)


# One-line hover summary of a chat thread (generated by Haiku, cached per thread).
# Reference popups ("What is it about?" on a citation). These used to call the Anthropic
# API straight from the page with an API key kept in the browser's localStorage. When this
# server is running they come here instead and use the reader's `claude` login, so the
# browser needs no key. (The key path stays in the page only for copies opened without the
# server.) Same prompts as the page's, built here from the citation + its passage.
REFPOP_MODEL = "sonnet"
REFPOP_EFFORT = "low"
REFPOP_SUMMARY_PROMPT = (
    'A reader is going through a super-casual, friendly blog-style retelling of the paper '
    '"{title}". They clicked "What is it about?" on this citation:\n\n{citation}\n\n{context}'
    'Use web search to find this specific cited work (search its title + authors). Based on what '
    'you find, reply in EXACTLY this form and nothing else:\n'
    'SUMMARY: <1, at most 2, SHORT breezy sentences — what this work is/does, in the most casual '
    'plain-English way possible (as colloquial as a friendly blog, or more). No jargon you wouldn\'t '
    'say out loud; no "this paper" preamble — just dive in.>\n'
    'RELEVANCE: <one short, casual sentence on why THIS passage reaches for it — grounded in the '
    'passage above, not a guess about the whole paper.>\n'
    'Keep it tight and human. Base the summary on the search; if nothing turns up, say so briefly '
    'instead of inventing.')
REFPOP_RELEVANCE_PROMPT = (
    'In a casual, friendly blog retelling of "{title}", the reader is looking at a citation to '
    'this work:\n{citation}\n{summary}\nHere is the EXACT passage that cites it:\n"{passage}"\n\n'
    'Reply with ONE short, casual sentence on why THIS passage reaches for that work — grounded '
    'in the passage above, not a guess about the whole paper. Just the sentence: no label, no preamble.')


def _parse_refpop(text):
    t = re.sub(r"\*\*", "", text or "")
    t = re.sub(r"(?m)^#+\s*", "", t).strip()
    m = re.search(r"SUMMARY:\s*([\s\S]*?)\s*(?:RELEVANCE:\s*([\s\S]*))?$", t, re.I)
    if not m:
        return {"summary": t, "relevance": ""}
    return {"summary": (m.group(1) or t).strip(), "relevance": (m.group(2) or "").strip()}


SUMMARY_PROMPT = (
    "Below is a short chat between a reader and an assistant about a passage in a paper. "
    "Summarize it in ONE very short, informal sentence — what the reader was after, or what it "
    "was about. If the chat reached a clear answer or conclusion, add a SECOND short sentence "
    "with it, prefixed exactly 'Conclusion: '. If there's no real conclusion yet, give only the "
    "first sentence. No preamble, no markdown — just the 1-2 sentences.")


def _parse_summary(text):
    # collapse to one line, then split on the LAST "Conclusion:" marker wherever it sits
    # (the model often writes it inline, not on its own line)
    text = re.sub(r"\s+", " ", (text or "").strip())
    marks = list(re.finditer(r"(?i)\bconclusion\s*:\s*", text))
    if marks:
        m = marks[-1]
        return text[:m.start()].strip(), text[m.end():].strip()
    return text, ""


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(SERVER["root"]), **k)

    def log_message(self, *a):
        pass  # quiet

    # ---- which post does a /__chat/ request belong to? ----
    def _chat_route(self):
        """For a `…/__chat/<endpoint>` path, return (post_dir | None, endpoint). The post
        is the path prefix before `/__chat/` (empty prefix = the root is itself a post).
        Returns (None, None) when the path isn't a chat path."""
        path = urlsplit(self.path).path
        marker = "/__chat/"
        i = path.find(marker)
        if i < 0:
            return None, None
        endpoint = path[i + len(marker):]
        sub = unquote(path[:i]).strip("/")
        root = SERVER["root"]
        post_dir = (root / sub) if sub else root
        try:
            post_dir = post_dir.resolve()
            post_dir.relative_to(root.resolve())     # guard against path traversal
        except Exception:
            return None, endpoint
        return (post_dir if post_dir.is_dir() else None), endpoint

    # ---- helpers ----
    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _sse_open(self):
        # Connection: close (not keep-alive) so the browser sees the body END when we
        # finish — otherwise reader.read() never resolves `done` and the client's send
        # loop hangs (Send button stuck disabled). The client also breaks on our own
        # {"done": true} event, but closing the socket is the correct HTTP signal.
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

    def _sse(self, d):
        self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
        self.wfile.flush()

    # ---- who may talk to us ----
    # The server binds 127.0.0.1, but a browser will still send it requests from ANY site the
    # reader visits. Three checks keep the chat (and the reader's Claude/ChatGPT usage, and
    # their chat history) to the pages this server itself serves:
    #  - Host must be this server (127.0.0.1 / localhost / [::1] on our port). That defeats
    #    DNS rebinding, where evil.example is re-pointed at 127.0.0.1 so the browser treats
    #    the server as evil.example's own origin and lets it read every reply.
    #  - Every /__chat/ call must come from our own pages: Origin (when sent) must be ours,
    #    and Sec-Fetch-Site (when sent) must be same-origin. A GET counts too: summary/<id>
    #    starts a model run, and an <img src> on any site can fire a GET.
    #  - A POST must be application/json. A cross-site page can't send that without a CORS
    #    preflight, which this server never approves.
    # Plain pages (posts, the menu, the icon) stay open to cross-site NAVIGATION (a link
    # from elsewhere), but still need the right Host.
    def _allowed_hosts(self):
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    def _refuse(self, why):
        b = json.dumps({"error": "forbidden: " + why}).encode()
        self.send_response(403)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
        return False

    def _guard(self, api, post=False):
        """True if this request may proceed; otherwise answers 403 and returns False."""
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self._allowed_hosts():
            return self._refuse("wrong host")
        if not api:
            return True
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower().rstrip("/") not in {
                "http://" + h for h in self._allowed_hosts()}:
            return self._refuse("cross-origin request")
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None and site not in ("same-origin", "none"):
            return self._refuse("cross-site request")
        if post and not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return self._refuse("expected application/json")
        return True

    def do_HEAD(self):
        if self._guard(api="/__chat/" in urlsplit(self.path).path):
            self._static_csp = not self._is_post_page()
            return super().do_HEAD()

    # Only a post's own index.html carries the page CSP (a meta tag). Any OTHER file served
    # from the posts folder (build/sections/*.html, a figure .svg, …) is on the same origin,
    # so if a malicious PDF got a script into one, an article link to it would run that
    # script with the post's localStorage and same-origin /__chat/ access. So everything
    # else is served `sandbox`ed: an opaque origin with no scripts. (A response's CSP
    # doesn't apply when a post loads it as an image or stylesheet, so figures still show.)
    STATIC_CSP = "sandbox; script-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'"

    def _is_post_page(self):
        try:
            f = Path(self.translate_path(self.path)).resolve()
            root = SERVER["root"].resolve()
        except Exception:
            return False
        if f.is_dir():
            f = f / "index.html"
        # the root itself (--dir pointed at one post) or a top-level post folder
        return f.name == "index.html" and f.is_file() and root in (f.parent, f.parent.parent)

    def end_headers(self):
        if getattr(self, "_static_csp", False):
            self.send_header("Content-Security-Policy", self.STATIC_CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    # ---- routes ----
    def do_GET(self):
        if not self._guard(api="/__chat/" in urlsplit(self.path).path):
            return
        if urlsplit(self.path).path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png",
                                        "/favicon.ico", "/favicon.png"):
            import base64
            data = base64.b64decode("".join(ICON_PNG_B64))
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            return self.wfile.write(data)
        post_dir, endpoint = self._chat_route()
        if endpoint is not None:
            if endpoint == "ping":
                return self._json({"ok": True})            # server is up (post-agnostic)
            if endpoint == "models":
                return self._json({"models": available_models()})   # post-agnostic too
            if post_dir is None:
                return self._json({"error": "unknown post"}, 404)
            ctx = get_ctx(post_dir)
            if endpoint == "threads":
                return self._json(ctx.thread_list())
            if endpoint.startswith("thread/"):
                return self._json(ctx.get_thread(endpoint.split("/", 1)[1]) or {})
            if endpoint == "definitions":
                return self._json(ctx.define_list())
            if endpoint == "rewrites":
                return self._json(ctx.rewrite_list())
            if endpoint.startswith("summary/"):
                return self._json(ctx.summarize_thread(endpoint.split("/", 1)[1]))
            return self._json({"error": "not found"}, 404)
        # static files; a bare "/" with no index.html at the root → the post listing
        p = urlsplit(self.path).path
        if p in ("/", "") and not (SERVER["root"] / "index.html").exists():
            return self._serve_index()
        self._static_csp = not self._is_post_page()
        return super().do_GET()

    def do_POST(self):
        if not self._guard(api=True, post=True):
            return
        post_dir, endpoint = self._chat_route()
        if endpoint == "refsummary":
            if post_dir is None:
                return self._json({"error": "unknown post"}, 404)
            return self._refsummary(get_ctx(post_dir))
        if endpoint in ("send", "define", "rewrite", "unhighlight"):
            if post_dir is None:
                return self._json({"error": "unknown post"}, 404)
            ctx = get_ctx(post_dir)
            if endpoint == "unhighlight":
                try:
                    data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                except Exception:
                    return self._json({"error": "bad request"}, 400)
                if data.get("kind") not in ("def", "rw", "thread") or not data.get("id"):
                    return self._json({"error": "need kind (def|rw|thread) and id"}, 400)
                ok = ctx.unhighlight(data["kind"], str(data["id"]), data.get("thread"))
                return self._json({"ok": ok}, 200 if ok else 404)
            if endpoint == "send":
                return self._chat(ctx)
            return self._define(ctx) if endpoint == "define" else self._rewrite(ctx)
        self.send_error(404)

    # ---- landing page: list every post under the root ----
    def _serve_index(self):
        root = SERVER["root"]
        infos = {}
        for child in sorted(root.iterdir(), key=lambda c: c.name.lower()):
            if child.is_dir() and (child / "index.html").exists():
                try:
                    infos[child.name] = post_info(child)
                except Exception:
                    infos[child.name] = {"title": None, "dek": None, "concise": False, "authors": None,
                                         "first": "", "last": "", "pub": "", "pub_label": "",
                                         "hash": "", "mtime": 0}
        modified = modified_dates(root, infos)
        cards = []
        for name, i in infos.items():
            title = i["title"] or name
            esc = lambda v: html.escape(str(v), quote=True)
            badge = '<span class="badge">Summary</span>' if i["concise"] else ''
            authors_html = f'<div class="authors">{esc(i["authors"])}</div>' if i["authors"] else ''
            dek_html = f'<div class="dek">{esc(i["dek"])}</div>' if i["dek"] else ''
            try:
                created = _created(root / name)
            except OSError:
                created = 0
            cards.append(
                f'<a class="post" href="/{esc(name)}/" data-created="{created}" '
                f'data-modified="{modified.get(name, 0)}" data-first="{esc(i["first"])}" '
                f'data-last="{esc(i["last"])}" data-title="{esc(title)}" data-pub="{esc(i["pub"])}" '
                f'data-publabel="{esc(i["pub_label"])}">'
                f'<div class="body"><div class="t">{esc(title)}{badge}</div>'
                f'{authors_html}{dek_html}<div class="sortval"></div></div>'
                f'<span class="go">&rarr;</span></a>'
            )
        rows = "\n".join(cards) or ('<div class="empty">No posts here yet — build one with the '
                                    'paper2blogpost skill; it lands in this folder automatically.</div>')
        count = f"{len(infos)} post" + ("" if len(infos) == 1 else "s")
        import secrets
        nonce = secrets.token_urlsafe(18)          # fresh per response: only our script runs
        body = INDEX_HTML.format(rows=rows, root=html.escape(str(root)), count=count,
                                 script=INDEX_JS, nonce=nonce).encode()
        self.send_response(200)
        self.send_header("Content-Security-Policy", f"script-src 'nonce-{nonce}'; object-src 'none'; "
                                                    "base-uri 'none'; frame-src 'none'")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _chat(self, ctx):
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._json({"error": "bad request"}, 400)

        tid = (data.get("threadId") or uuid.uuid4().hex)
        raw = (data.get("message") or "").strip()
        kind = data.get("kind") or "chat"            # 'chat' | 'ask' | 'rewrite'
        anchor = data.get("anchor")                  # {quote, sectionId, start, length}
        quote = (anchor or {}).get("quote", "") if anchor else ""
        model = data.get("model")
        effort = data.get("effort")
        internet = bool(data.get("internet"))
        widgets = bool(data.get("widgets"))          # the page can draw ```widget blocks

        # Compose the actual prompt from the action kind + any highlighted passage.
        if kind == "rewrite":
            msg = ("Rewrite the following passage from the post to be clearer and easier to "
                   "read, while preserving its exact meaning and all technical content. Return "
                   f'only the rewritten passage, with no preamble.\n\nPASSAGE:\n"{quote}"')
            if raw:
                msg += f"\n\nExtra instruction from the reader: {raw}"
        elif quote and raw:
            msg = (f'The reader highlighted this passage from the post:\n\n"{quote}"\n\n'
                   f"Their question about it: {raw}")
        elif quote:
            msg = (f'The reader highlighted this passage and wants to talk about it:\n\n"{quote}"\n\n'
                   "Explain it briefly and invite their question.")
        else:
            msg = raw
        if not msg:
            return self._json({"error": "empty message"}, 400)

        th = ctx.get_thread(tid)
        session_id = th.get("sessionId") if th else None
        history = list(th.get("messages", [])) if th else []
        openai = is_openai(model)
        if history and (openai or not session_id or
                        th.get("sessionTurns", len(history)) < len(history)):
            # No session that has seen the whole thread (OpenAI runs are ephemeral, or the
            # thread went through an OpenAI model since Claude's last turn): replay it.
            msg = _replay(history, (th or {}).get("anchor"), msg)
            session_id = None

        self._sse_open()
        if openai:
            text = self._run_codex(ctx, msg, model, effort, internet, widgets)
            new_sid = None                       # keep the thread's Claude session as it is
        else:
            text, new_sid = self._run(ctx, msg, session_id, model, effort, internet,
                                      stream_text=True, widgets=widgets)
        text = text.strip()
        # store the reader's raw message (or a label for actions with no typed text)
        display = raw or ("Rewrite this for clarity" if kind == "rewrite" else
                          ("(about the highlighted passage)" if quote else msg))
        ctx.save_turn(tid, new_sid, anchor, kind, display, text,
                      settings={"model": model, "effort": effort, "internet": internet},
                      claude_turn=not openai and bool(new_sid))
        self._sse({"done": True, "threadId": tid, "sessionId": new_sid})

    def _run(self, ctx, message, session_id, model, effort, internet, stream_text=True, widgets=False):
        """Stream one claude turn: always emit phase pills; emit text deltas only when
        stream_text. Returns (full_text, new_session_id). Caller must _sse_open() first."""
        full, new_sid = [], session_id
        for ev in ctx.run_claude(message, session_id, model=model, effort=effort, internet=internet,
                                 widgets=widgets):
            t = ev.get("type")
            if t == "system" and ev.get("subtype") == "init" and ev.get("session_id"):
                new_sid = ev["session_id"]
            elif t == "stream_event":
                e = ev.get("event", {})
                et = e.get("type")
                if et == "content_block_start":
                    # earliest signal of what the agent is doing next (no input yet)
                    cb = e.get("content_block", {}) or {}
                    ct = cb.get("type")
                    if ct in ("thinking", "redacted_thinking"):
                        self._sse({"phase": "Thinking", "icon": "💭"})
                    elif ct == "tool_use":
                        label, icon = _tool_phase(cb.get("name"))
                        self._sse({"phase": label, "icon": icon})
                    elif ct == "text":
                        self._sse({"phase": None})            # the answer is starting
                elif et == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    txt = e["delta"]["text"]
                    full.append(txt)
                    if stream_text:
                        self._sse({"delta": txt})
            elif t == "assistant":
                # the consolidated turn carries each tool_use's full input — refine the
                # pill with a detail (the query / page / file), and act as a fallback if
                # partial content_block_start events weren't emitted.
                for blk in (ev.get("message", {}).get("content") or []):
                    if isinstance(blk, dict) and blk.get("type") == "tool_use":
                        label, icon = _tool_phase(blk.get("name"))
                        detail = _tool_detail(blk.get("name"), blk.get("input"))
                        self._sse({"phase": (label + ": " + detail) if detail else label, "icon": icon})
            elif t == "user":
                # a tool returned its result — Claude is about to read it
                content = ev.get("message", {}).get("content") or []
                if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                    self._sse({"phase": "Reading the results", "icon": "📑"})
            elif t == "result":
                if ev.get("session_id"):
                    new_sid = ev["session_id"]
                if not full and ev.get("result"):
                    self._sse({"phase": None})
                    full.append(ev["result"])
                    if stream_text:
                        self._sse({"delta": ev["result"]})
            elif t == "_error":
                self._sse({"phase": None})
                self._sse({"error": ev.get("message", "claude error")})
        return "".join(full), new_sid

    def _run_codex(self, ctx, message, model, effort, internet, widgets=False):
        """One OpenAI turn through `codex exec`, on the same SSE protocol as _run. Codex
        reports whole items, not token deltas, so the answer arrives in one piece; its
        progress notes ("I'll check the proceedings") become the phase pill meanwhile."""
        final, notes = [], []
        self._sse({"phase": "Thinking", "icon": "💭"})
        for ev in run_codex(ctx.chatdir, message, model, effort=effort, internet=internet,
                            widgets=widgets):
            t = ev.get("type")
            item = ev.get("item") or {}
            it = item.get("type")
            if t == "item.started" and it == "web_search":
                self._sse({"phase": "Searching the web", "icon": "🌐"})
            elif t == "item.completed" and it == "web_search":
                act = item.get("action") or {}
                q = act.get("query") or item.get("query") or ""
                url = act.get("url") or (q if q.startswith("http") else "")
                if url:
                    self._sse({"phase": "Reading a web page: " + url.split("://")[-1][:46], "icon": "🌐"})
                else:
                    self._sse({"phase": "Searching the web" + (f": “{q[:48]}”" if q else ""), "icon": "🌐"})
            elif t == "item.started" and it == "reasoning":
                self._sse({"phase": "Thinking", "icon": "💭"})
            elif t == "item.completed" and it == "agent_message":
                txt = item.get("text") or ""
                if item.get("phase") == "commentary":
                    notes.append(txt)
                    self._sse({"phase": txt[:80], "icon": "💭"})
                else:
                    final.append(txt)
            elif t == "turn.failed" or t == "error" or t == "_error":
                err = (ev.get("error") or {}).get("message") if t == "turn.failed" else ev.get("message")
                self._sse({"phase": None})
                self._sse({"error": err or "codex error"})
        text = "\n\n".join(x for x in final if x) or "\n\n".join(notes)
        self._sse({"phase": None})
        if text:
            self._sse({"delta": text})
        return text

    def _refsummary(self, ctx):
        """A reference popup's text, through the reader's claude login (see REFPOP_*).
        mode "summary": what the cited work is + why this passage cites it (web search on).
        mode "relevance": only the why, for a work already summarized (no search)."""
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except Exception:
            return self._json({"error": "bad request"}, 400)
        clip = lambda k, n: str(data.get(k) or "").strip()[:n]
        title, citation, passage = clip("title", 300), clip("citation", 1500), clip("context", 2000)
        if not citation:
            return self._json({"error": "no citation"}, 400)
        if data.get("mode") == "relevance":
            summary = clip("summary", 1000)
            prompt = REFPOP_RELEVANCE_PROMPT.format(
                title=title or "this paper", citation=citation, passage=passage,
                summary=f"(In brief, that work: {summary})\n" if summary else "")
            text, err = ctx.one_shot(prompt, REFPOP_MODEL, REFPOP_EFFORT, False)
            if err and not text:
                return self._json({"error": err}, 502)
            rel = re.sub(r"^\s*RELEVANCE:\s*", "", re.sub(r"\*\*", "", text), flags=re.I).strip()
            return self._json({"relevance": rel})
        ctxline = (f"Here is the EXACT passage where this paper cites it — use this (not the whole "
                   f"paper) to say why it's cited:\n\"{passage}\"\n\n") if passage else ""
        prompt = REFPOP_SUMMARY_PROMPT.format(title=title or "this paper", citation=citation,
                                              context=ctxline)
        text, err = ctx.one_shot(prompt, REFPOP_MODEL, REFPOP_EFFORT, True)
        if not text:
            return self._json({"error": err or "No summary came back (try again)."}, 502)
        return self._json(_parse_refpop(text))

    def _define(self, ctx):
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._json({"error": "bad request"}, 400)
        anchor = data.get("anchor") or {}
        term = (data.get("term") or anchor.get("quote") or "").strip()
        context = (data.get("context") or "").strip()[:1500]
        if not term:
            return self._json({"error": "no term"}, 400)

        # Dedup: if this term (modulo case / space / newline / hyphen) was already defined,
        # reuse that definition for the new selection — no LLM call.
        norm = _norm_term(term)
        prior = next((r for r in ctx.definitions.values() if _norm_term(r.get("term", "")) == norm), None)
        self._sse_open()
        if prior:
            obj = {k: prior[k] for k in ("term", "definition", "source", "paper_quote", "reference")
                   if prior.get(k) is not None}
            obj["reused"] = True
            did = uuid.uuid4().hex
            ctx.save_definition(did, anchor, obj)
            return self._sse({"define": {"id": did, **obj}, "done": True})

        msg = DEFINE_PROMPT.format(term=term, context=context or "(none provided)")
        # Sonnet / medium, internet ON — tier 2 may need to follow a reference on the web.
        text, _ = self._run(ctx, msg, None, DEFINE_MODEL, DEFINE_EFFORT, True, stream_text=False)
        obj = _parse_define(text, term)
        did = uuid.uuid4().hex
        ctx.save_definition(did, anchor, obj)
        self._sse({"define": {"id": did, **obj}, "done": True})

    def _rewrite(self, ctx):
        """Select-text → Rewrite for clarity. Produce a clearer version of the passage and
        persist it — the front-end shows it on hover of the highlight (no chat is opened)."""
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._json({"error": "bad request"}, 400)
        anchor = data.get("anchor") or {}
        passage = (data.get("quote") or anchor.get("quote") or "").strip()
        if not passage:
            return self._json({"error": "no passage"}, 400)
        self._sse_open()
        msg = REWRITE_PROMPT.format(passage=passage)
        text, _ = self._run(ctx, msg, None, REWRITE_MODEL, REWRITE_EFFORT, False, stream_text=False)
        rewrite = text.strip().strip('"').strip()      # models sometimes wrap the passage in quotes
        rid = uuid.uuid4().hex
        ctx.save_rewrite(rid, anchor, {"original": passage, "rewrite": rewrite})
        self._sse({"rewrite": {"id": rid, "original": passage, "rewrite": rewrite}, "done": True})


# ---------------------------------------------------------------------------
# Auto-start at login (macOS launchd). `--install` writes a LaunchAgent so the
# server is always running — open any post and chat just works, no manual launch.
# ---------------------------------------------------------------------------
LAUNCHD_LABEL = "com.paper2blogpost.chat"


def _plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"


def _support_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "paper2blogpost"


def install_launchd(root: Path, port: int, model: str):
    import plistlib
    import shutil
    if sys.platform != "darwin":
        raise SystemExit("--install sets up a macOS LaunchAgent; on Linux use systemd --user "
                         "or just run the server in the background. See references/chat-mode.md.")
    # A LaunchAgent runs detached from any Terminal — it does NOT inherit the shell's file
    # permissions. If this script lives under a TCC-protected folder (Desktop/Documents/
    # Downloads/iCloud Drive/…), which it commonly does if the skill sits in a project repo,
    # the launchd process gets "Operation not permitted" trying to even read the file, and
    # macOS's Full Disk Access picker won't let you grant access to a symlink (which python3
    # binaries under Xcode's Command Line Tools usually are) — a dead end either way.
    # Fix: copy the script to Application Support, which macOS does NOT protect (it's the
    # standard place for a background helper's own files), and launch from there instead.
    # Re-run --install whenever the skill's chat-server.py is updated to refresh this copy.
    support_dir = _support_dir()
    support_dir.mkdir(parents=True, exist_ok=True)
    installed_script = support_dir / "chat-server.py"
    shutil.copy2(Path(__file__).resolve(), installed_script)

    prog = [sys.executable, str(installed_script), "--dir", str(root), "--port", str(port)]
    if model:
        prog += ["--model", model]
    logdir = Path.home() / "Library" / "Logs"
    logdir.mkdir(parents=True, exist_ok=True)
    log = str(logdir / "paper2blogpost-chat.log")
    plist = {
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": prog,
        "RunAtLoad": True,
        "KeepAlive": True,                 # restart if it ever dies
        "WorkingDirectory": str(root),
        "StandardOutPath": log,
        "StandardErrorPath": log,
        # launchd jobs get a bare PATH; carry the current one so `claude` is found.
        "EnvironmentVariables": {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin")},
    }
    p = _plist_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        plistlib.dump(plist, f)
    subprocess.run(["launchctl", "unload", str(p)], capture_output=True)
    r = subprocess.run(["launchctl", "load", "-w", str(p)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"launchctl load failed: {r.stderr.strip() or r.stdout.strip()}")
    print(f"✓ Installed — the chat server now auto-starts at login and is running now.")
    print(f"  serving:  {root}  →  http://127.0.0.1:{port}/")
    print(f"  running:  {installed_script}  (a copy — re-run --install after script updates)")
    print(f"  logs:     {log}")
    print(f"  uninstall: python {Path(__file__).name} --uninstall")


def uninstall_launchd():
    p = _plist_path()
    found = p.exists()
    if found:
        subprocess.run(["launchctl", "unload", "-w", str(p)], capture_output=True)
        p.unlink()
    support = _support_dir()
    if support.exists():
        import shutil
        shutil.rmtree(support, ignore_errors=True)
        found = True
    print("✓ Uninstalled — auto-start removed and the server stopped." if found
          else "Nothing to uninstall (no LaunchAgent found).")


def main():
    ap = argparse.ArgumentParser(
        description="Local companion server for paper2blogpost. Serves one post OR a whole "
                    "folder of posts, and bridges each post's in-page chat to your `claude` CLI.")
    ap.add_argument("--dir", default=str(POSTS_ROOT),
                    help="a single post folder, OR a folder containing many post folders "
                         "(default: ~/.paper2blogpost/posts, the central store the skill builds into)")
    ap.add_argument("--port", type=int, default=8877)
    ap.add_argument("--model", help="claude model for the chat (default: your CLI default; "
                                     "e.g. haiku for snappier replies — aliases like haiku / "
                                     "sonnet / opus track the newest model your CLI knows)")
    ap.add_argument("--install", action="store_true",
                    help="install a macOS LaunchAgent so the server auto-starts at login, then exit")
    ap.add_argument("--uninstall", action="store_true", help="remove the LaunchAgent, then exit")
    args = ap.parse_args()

    root = Path(args.dir).expanduser().resolve()

    if args.uninstall:
        return uninstall_launchd()
    if args.install:
        root.mkdir(parents=True, exist_ok=True)
        return install_launchd(root, args.port, args.model)

    root.mkdir(parents=True, exist_ok=True)
    SERVER["root"] = root
    SERVER["model"] = args.model

    single = (root / "index.html").exists()
    posts = [] if single else [c.name for c in sorted(root.iterdir())
                               if c.is_dir() and (c / "index.html").exists()]

    threading.Thread(target=available_models, daemon=True).start()   # warm the picker list
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"paper2blogpost chat server → {url}")
    if single:
        print(f"  serving:  {root}  (single post)")
    else:
        print(f"  serving:  {root}  ({len(posts)} post{'' if len(posts)==1 else 's'})")
        for name in posts[:12]:
            print(f"     • {url}{name}/")
    print("  Ctrl-C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye.")


if __name__ == "__main__":
    main()
