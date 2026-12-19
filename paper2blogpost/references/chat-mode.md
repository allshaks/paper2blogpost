# Chat mode (local companion server)

The post can become something you *think with*: a collapsible sidebar chat that
answers questions about the paper, grounded in its full text. This is a **local
powered mode** — it lights up only when a small companion server is running next
to the post; a plain or shared copy stays a clean static read.

## How it fits together

- **`scripts/chat-server.py`** — **one** local server (binds `127.0.0.1` only) for
  *all* your posts; you set it up once. It:
  1. serves a folder of posts — by default the **central store**
     `~/.paper2blogpost/posts/` that the skill builds every post into; the landing page
     at `/` is a designed **menu** (warm cards with each post's title, dek, and a
     "Summary" badge for concise posts) with a **Sort by** control — date created, date
     modified, first/last author surname, paper title, or publication date, either
     direction, remembered per browser. Created = the post folder's birth time; modified
     = when the post's *content* last changed (the server fingerprints title, dek, citation
     and article text, tags stripped, and keeps `{hash, modified}` per post in
     `<root>/.menu-dates.json`, so `--upgrade` re-skins don't count; first sighting seeds
     from the newest file in `build/`/`figures/`). Authors and publication date are parsed
     from the hero citation line (`YYYY-MM` from an arXiv id, else the year after the
     title); `build/meta.json` may override them with `"authors": [...]` (full list, when
     the line says "et al.") and `"published": "YYYY-MM"`. Each post is served at `/<post-name>/` (it
     also accepts a single post folder directly). Every post carries a **"← Posts"** link
     (top-right controls, shown only when served) to get back to that menu, and
  2. bridges each post's in-page chat to the user's **`claude` CLI** (their Claude
     Code login — no API key). A thread maps to a resumable `claude` session id.
- **Per-post state, created lazily**: the first time a post is chatted with, the
  server writes `<post>/chat/CLAUDE.md` (a guide + that post's paper text from
  `<post>/chat/paper.md`) and reads/writes `<post>/chat/threads.json`. `claude` runs
  from `<post>/chat/`, so every turn is grounded in *that* paper (cached after the
  first call). **Setting this up costs no model tokens — only actually chatting does.**
- **Front-end**: the template's `#chat` sidebar pings `__chat/ping` — a **relative**
  URL, so it resolves to `/<post>/__chat/ping` wherever the post is mounted (and to a
  dead URL under `file://`, leaving plain copies static). If the server answers, the
  "💬 Ask AI" launcher appears. Messages stream back token by token over SSE.

The server quiets the user's global Claude Code environment selectively — it loads
**no MCP servers** (`--strict-mcp-config --mcp-config '{"mcpServers":{}}'`) and
appends a persona system prompt that overrides any injected output style (so you
don't get "★ Insight" blocks in a reader chat). It deliberately does **not** use
`--bare`, because that would force an API key and drop the CLAUDE.md grounding.

## What the skill must do at build time

**Nothing extra.** The post is built directly into the server's posts root (the central
store `~/.paper2blogpost/posts/<paper-slug>-blogpost/`), and `assemble.py` automatically
writes the grounding text to `<post>/chat/paper.md` (always the *full* paper text — even
for a concise summary post, so the chat can answer in depth about the parts the summary
left out). Everything else (`CLAUDE.md`, `threads.json`) the server creates itself,
lazily, in `<post>/chat/`. If `paper.md` is somehow absent the chat still works but
won't be grounded.

## Running it (tell the user)

**Recommended — set up once, runs forever.** Install a login agent (macOS) that keeps
the server up, so afterwards every post just works with nothing to launch:

```bash
python scripts/chat-server.py --install [--dir ~/.paper2blogpost/posts] [--model haiku]
# auto-starts now and at every login; open http://127.0.0.1:8877/ and pick a post.
# remove later with:  python scripts/chat-server.py --uninstall
```

**Or just run it in the foreground** (a folder of posts, or one post):

```bash
python scripts/chat-server.py --dir <folder-of-posts | single-post> [--model …]
```

`--model` is the *default*; the reader can pick model + effort live in the chat header
(see below), which overrides it per message. `--install` writes a macOS LaunchAgent
(`~/Library/LaunchAgents/com.paper2blogpost.chat.plist`); on Linux, run the foreground
command from a `systemd --user` service or a login script instead.

## In the chat UI

- **Model + effort pickers** in the header (low…max effort). Sent per message. The
  default is **Sonnet** / medium (the last-used choice is remembered in localStorage).
  The picker sends the CLI's **aliases** (`fable` / `opus` / `sonnet` / `haiku`), and so
  do Define, Rewrite, and the hover summaries. Each resolves to the newest model *the
  installed `claude` CLI* knows, so **keep the CLI updated** (`claude update`; no server
  restart needed, since every request spawns a fresh `claude`). An old CLI silently serves
  the previous generation, and can't run models newer than itself at all (API 400).
  **The picker shows the real versions** ("Opus 5.5", "Haiku 5.5"; hover shows the exact
  id), from `GET …/__chat/models`. The server asks the CLI itself: it spawns
  `claude -p --model <alias>`, reads the stream-json `init` event (which names the
  resolved model *before* any API request), and kills it: ~0.5 s, zero tokens. The list
  is cached for an hour, so a `claude update` shows up without a restart; the static
  options are the offline fallback. Effort is dropped only for models that reject it
  (Haiku 4.5 and older, judged from the resolved id in `rejects_effort`).
- **The effort menu follows the model.** Each `…/__chat/models` entry carries its own
  `efforts` and `defaultEffort`: low…max for Claude (none for Haiku 4.5, where the menu
  hides), and for OpenAI whatever the Codex models cache lists, e.g. GPT-6.3-Astra adds
  `ultra` and `persistent` above max, with the CLI's descriptions as tooltips
  (`effortNotes`). The page remembers one choice per provider, and falls back to the
  model's default when a model lacks it. Both extra levels were tried in the chat run
  (read-only, `--no-subagents`), and both answer.
- **OpenAI models in the picker** (own "OpenAI" group, under the Claude ones). They run
  through the **Codex CLI** with the reader's own **ChatGPT sign-in**: no API key, the
  same deal as `claude login`. The server finds the CLI on `PATH` or inside the ChatGPT
  app (`/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex`) and lists the
  group only if `codex login status` says it's signed in. The list comes from the CLI's
  own models cache (`~/.codex/models_cache.json`, no request): the newest model of each
  family (`gpt-<ver>-<family>`, `visibility: list`). Values are `openai:<slug>`.
  Each turn is one `codex exec --json --ephemeral --ignore-user-config` in `chat/`:
  - **Grounding**: the server writes `chat/AGENTS.md` (same text as `CLAUDE.md`), which
    Codex auto-loads; `project_doc_max_bytes` is raised so the whole paper fits.
  - **No tools but the web**: the shell, browser, computer-use, apps, plugins and
    subagents are off and the sandbox is read-only. Web search runs inside Codex's
    "code mode" (a JS sandbox with no `fs` / `require` / `fetch`), so `code_mode_host`
    stays on only while the 🌐 toggle is (`web_search="live"`); with the toggle off it is
    disabled too (`web_search="disabled"`). Probed: asked to read a file by any means,
    the model got `ReferenceError`s and the file never reached it.
  - **The ChatGPT sign-in, never a key**: `OPENAI_API_KEY` / `CODEX_API_KEY` are removed
    from the CLI's environment, so a key in your shell can't take over the billing.
  - The message goes after `--`, so one that starts with "-" isn't read as a flag.
  - **The persona** goes in as `developer_instructions`.
  - **History**: `--ephemeral` keeps paper chats out of the ChatGPT/Codex app's history,
    so each turn replays the thread from `threads.json` (`_replay`). Switching models
    mid-thread works both ways: `sessionTurns` records how much of the thread the Claude
    session has seen, and if an OpenAI turn came after it, the next Claude turn starts a
    fresh session with the replayed thread instead of `--resume`.
  - Codex reports whole items, not token deltas, so the answer appears in one piece; its
    progress notes ("I'll check the proceedings") show in the activity pill meanwhile.
  Define, Rewrite and the hover summaries stay on Claude.
- **🌐 Web toggle** — off runs a pure grounded chat (`--tools ""`, fast); on gives
  Claude `WebSearch`/`WebFetch` so it can look things up. Remembered in localStorage.
  **Both flags are required**: `--tools` only makes a tool *available*, while
  `--allowedTools` *grants permission* to run it. With only `--tools`, a headless `-p` run
  has no way to approve the call, so it's denied and the reply is "I need permission to
  search the web" — the toggle looks on but nothing searches. The server passes both.
- **Multiple chats** — `＋` starts a new thread; `☰` lists every chat opened in this
  paper (with a `passage`/`rewrite` badge) to switch between them, and a **← Back to
  current chat** row returns you to the one you were in without picking another (the
  list overlay covers the header, so this is the way back out). Threads live in
  `chat/threads.json`, each mapped to a resumable `claude` session.
- **Select any passage** → a small bubble offers **Ask** (opens a thread seeded with
  that passage so your question has context), **Rewrite for clarity**, or **Define**.
  **Ask** wraps the selection in a `<mark class="q-highlight" data-thread="…">` that
  *stays* as a visible trace; clicking it reopens that exact thread. Highlights persist
  via a text-offset `anchor` ({quote, sectionId, start, length}) stored on the thread and
  re-applied on load. A passage thread also shows a **backlink bar** at the top of the chat (the
  quote + **Jump ↗**) that smooth-scrolls the article to the passage and flashes it —
  so you can always get from the conversation back to the spot it's about.
  **Hovering** a highlight pops a one-line informal summary of that thread (+ a "Bottom
  line:" sentence if it reached a conclusion) — Haiku-generated, cached per thread via
  `GET …/__chat/summary/{tid}`.
  **Removing a highlight**: every highlight's hover popup (chat, definition, rewrite) has a
  **Remove highlight** button → `POST …/__chat/unhighlight {kind: def|rw|thread, id[, thread]}`.
  A definition or rewrite is deleted (it exists only as that highlight); a chat keeps its
  conversation in History — only its passage highlight is switched off (`highlight: false`
  on the thread, so it isn't redrawn on load, and its backlink bar just scrolls + flashes
  the passage). Removing a rewrite that a chat rides on switches that chat's highlight off too.
- **Live activity status** — while the agent works, a pill shows what it's doing
  right now (💭 Thinking · 🌐 Searching the web *"query"* · 📑 Reading the results ·
  📖 Reading · ⌘ Running a command · …), not just a spinner. The server taps
  `claude`'s `stream-json` events — `content_block_start` for the earliest signal of
  a thinking/tool block, the consolidated `assistant` turn to refine the pill with
  the tool's actual input (the search query, the file), and `user` tool-results to
  show it's reading what came back — and forwards each as a `{"phase","icon"}` SSE
  event. The pill clears the moment answer tokens start streaming. To add a label,
  extend `TOOL_PHASES` / `_tool_detail` in `chat-server.py`.
- **Contained scrolling** — the message list and thread list use
  `overscroll-behavior:contain`, so scrolling the chat to its top/bottom never
  spills over into scrolling the article underneath.
- **Define** — the select-text bubble also offers **Define**. It runs a fixed
  **Sonnet / medium** lookup (internet on) with a strict 3-tier strategy: (1) find a
  definition *in the paper* (returns a `paper_quote` to locate it); (2) else follow a
  nearby **citation** and define from that reference on the web (returns its URL / `[N]`);
  (3) else define *from memory*. The selection gets its own **terracotta** highlight
  (distinct from the teal chat ones), and hovering it shows a popup with the definition
  and a source link — **jump to it** in the paper (fuzzy-matched, since the article is a
  rewrite so the original phrasing rarely survives verbatim), **open** the external
  reference, or a note that it's from general knowledge. Definitions persist per-post in
  `chat/definitions.json` and re-apply on load. **Dedup**: before the LLM call, `_define`
  folds the term (case / spaces / newlines / hyphens / underscores) and reuses an existing
  definition if the same term was already defined — instant, no call. The definition text
  is LaTeX-aware: formulas render with MathJax in the popup (server repairs unescaped-
  backslash JSON). Server: `POST …/__chat/define` (SSE, same phase pills as chat) +
  `GET …/__chat/definitions`.
- **Rewrite for clarity** — like Define, this *doesn't open a chat*. It produces a
  clearer version of the passage (fixed **Sonnet / medium**, no web), marks the
  selection in **violet** (distinct from the teal Ask highlights and terracotta Define
  ones), and **hovering** shows the clearer version. **Clicking** the highlight starts a
  *new* chat seeded with that passage (and reopens it on later clicks) — so nothing is
  sent until you click. Persists per-post in `chat/rewrites.json`, re-applied on load. To
  avoid two overlapping marks when you both rewrite *and* chat about the same passage, the
  rewrite mark simply gains the thread id (`markForAnchor` finds it, so `doSend`/load skip
  the second highlight). Server: `POST …/__chat/rewrite` (SSE) + `GET …/__chat/rewrites`.
- **Click a display equation → Ask / Define it** — rendered math is an unselectable SVG,
  so instead of trying to select it, a **click** on any `<div class="equation">` opens the
  same bubble (Ask + Define; no "Rewrite" — meaningless for math). It hands Claude the
  equation's **exact LaTeX**, not a lossy text scrape: each equation's source is snapshotted
  into `data-tex` *before* MathJax swaps it for the SVG. An Ask thread seeds with the
  equation (shown rendered, with an "Equation N · Jump ↗" backlink) and, once you send,
  marks the equation with the same teal highlight as a passage (reopen on click, hover for
  the thread summary); Define tags it terracotta and explains it in the popup. Only lit up
  when the server is live (a small "💬 ask" hint appears on hover); a plain copy stays a
  static read. Display equations only for now — inline `$x_i$` symbols aren't clickable yet.
- **LaTeX math** — **both your own messages and the replies** render math with the
  page's MathJax: inline `$…$` and displayed `$$…$$` (the persona tells the model to emit
  real LaTeX). A shared `protectMath()` pulls math spans out before any markdown pass so
  `*`/`_` inside an equation aren't mangled; replies go through `mdLite` (markdown + math),
  your messages through `mdMath` (math only — text you typed literally isn't
  markdown-formatted), then `typesetMath()` typesets each *finished* message (streamed
  replies on done, restored history on load — not per-token). Display equations are kept compact
  in the bubble: `mdLite` strips the blank lines the model puts around `$$…$$` (which
  `white-space:pre-wrap` would otherwise render as a tall gap) and the chat CSS trims
  MathJax's default `1em` display margin to `.35em`; wide equations scroll
  (`overflow-x:auto`) instead of overflowing.

## Widgets: figures and interactive demos in the chat

Any chat model (Claude or GPT) can draw. When the reader asks for a figure, plot, diagram
or something interactive, or a picture clearly helps, the reply carries one fenced
` ```widget ` block: an HTML fragment (inline SVG, CSS, `<script>`). The instructions
(`WIDGET_GUIDE` in `chat-server.py`) are added to the persona **only when the page sends
`widgets: true`**, so posts built before widgets existed never get a block they would
show as raw code. Define, Rewrite and the hover summaries never get them.

- **Rendering** (`template.html`, next to `mdLite`): `mdLite` swaps each block for a
  placeholder ("🎨 Drawing a figure…" while it streams). The source goes in
  `WIDGET_SRC`, and `mountWidgets` builds the frame once the reply is finished, and for
  every reply restored from history. The block stays in `threads.json` as text, so a
  replayed thread lets the model edit its own figure ("make the slider go to 10").
- **The helper** (`WIDGET_LIB`, preloaded as `window.P2B`): `plot(target, {x, y?, fns,
  series, points, xlabel, ylabel})`, which draws axes, ticks, a legend and the post's
  colors and returns `{update}`; and `slider(target, {label, min, max, step, value,
  oninput})`. Models write `plot(f, range)` instead of placing pixels.
- **Theme**: the frame gets the page's CSS variables (`--ink`, `--accent`, …), and they
  are re-sent when the reader toggles dark mode. It sizes itself by `postMessage`.

### Widgets: what the sandbox stops

Model-written code is untrusted: the model reads the paper and, with 🌐 on, the web, and
either can carry a prompt injection. So the code never runs in the page. It runs inside
five layers:

1. `<iframe sandbox="allow-scripts">` with **no `allow-same-origin`**. The frame has an
   opaque origin, so it can't read the page, its `localStorage` (where the reader's
   Anthropic API key for the reference popups lives) or cookies. It also can't open popups,
   submit forms, or navigate the top window.
2. **The frame's CSP**: `default-src 'none'`, inline script/style only, `data:` images,
   `form-action 'none'`. It blocks `fetch`/XHR, WebSockets, images, fonts, scripts,
   workers, nested frames with a URL, and prefetch, including to the chat server on
   127.0.0.1.
3. **The page's CSP**, `frame-src 'none'` (in the template `<head>`). A sandboxed frame
   may always navigate *itself* (`location.href = 'https://…?data=…'`, a link `click()`,
   a meta refresh), and only the *embedding page's* `frame-src` governs that. `srcdoc`
   frames are exempt, so widgets still load. (The Navigation API is no help here:
   Chromium doesn't fire `navigate` for this case.)
4. **WebRTC is removed** before any model code runs. A STUN/TURN server address can carry
   data, and no CSP directive covers it (`webrtc 'block'` isn't supported). The
   constructors are defined as `undefined`, non-configurable.
5. **Trusted Types** (`require-trusted-types-for 'script'; trusted-types default`). A
   nested `srcdoc` frame would get fresh globals, WebRTC included. So every HTML sink
   (`srcdoc`, `innerHTML`, `insertAdjacentHTML`, `DOMParser`, `setAttribute`, …) goes
   through the boot script's `default` policy, which refuses frame markup, and the CSP
   allows no second policy. `widgetDoc` renames frame-like tags in the model's own markup
   (`<iframe>` → `<x-iframe>`) and strips `<meta>`/`<base>`.

As a backstop, the page removes a widget frame that loads a second time (an attempted
navigation).

**Measured** (2026-12-19), with a listener on TCP 8899 and UDP 3478 and headless
Chromium (Playwright's build, not the browser pane, which blocks unapproved hosts by itself
and so hides leaks). Each probe ran in the exact wrapper the page generates:
- Before the fix, four routes leaked: self-navigation by `href`, `replace`, link click and
  meta refresh. So did WebRTC, both direct and from a nested `srcdoc` frame created via the
  property, `setAttribute`, `setAttributeNode`, `innerHTML`, `insertAdjacentHTML` or
  `DOMParser`.
- After it, none did, `fetch` and images included. A frame in the model's static markup
  didn't leak either.
- A normal widget (the `P2B` plot plus `innerHTML`) still works.

**Safari 26.6** (2026-12-19, the reader's real Safari, same probe page): it supports Trusted
Types, nothing reached the listener, and the normal widget worked. The unprotected control
page leaked in Safari exactly as in Chromium (all four self-navigations plus WebRTC), so the
protections are what stop it.

The page's own policy is now `script-src 'nonce-…' 'strict-dynamic'` (see "Security"
below). A srcdoc frame inherits it, so the widget wrapper's scripts are stamped with the
nonce at build time, and `widgetDoc` gives the model's `<script>`s the page nonce at run
time. Inside the sandbox the nonce grants nothing: the frame still can't reach the page.
Inline `on…=` handlers are blocked, so `WIDGET_GUIDE` tells models to use
`addEventListener`.

**What a widget can still do**: it can show the reader anything, including misleading
content, a fake "sign in" box, or a wrong plot. It runs in a box under the reply, never
over the page, and it can't send anything anywhere. It can also use CPU (a busy loop),
which freezes only that frame in most browsers.

## Security

What is protected, against whom:

- **The server only answers its own pages** (`_guard` in `chat-server.py`). It binds
  127.0.0.1, but a browser sends it requests from any site the reader visits, so:
  - **Host** must be `127.0.0.1` / `localhost` / `[::1]` on our port. That defeats DNS
    rebinding, which would otherwise let a site read every reply, the chat history
    included.
  - **`/__chat/` calls** need our Origin (when sent) and `Sec-Fetch-Site: same-origin`
    (when sent). A GET counts too: `summary/<id>` starts a model run, and an `<img>` on
    any site can fire a GET.
  - **POSTs must be `application/json`**, which a cross-site page can't send without a
    CORS preflight that the server never approves.
  - **Plain pages** (posts, the menu) stay open to cross-site *navigation*, so links
    from elsewhere still work.
  - Measured: a page on another origin, in headless Chromium, deleted a highlight through
    the old server; the new one refuses it. curl probes of every case answer 403, while
    the app's own calls still pass.
- **No API key in the browser when the server runs**: reference popups go through
  `…/__chat/refsummary` and the reader's `claude` login (see reference-popups.md).
- **Only the template's scripts run on a post** (a CSP meta in the template).
  - `assemble.py`'s `with_csp_nonce` stamps a fresh random nonce on the template's
    `<script>` tags *before* the article is filled in. A `<script>`, `javascript:` link
    or `on…=` handler that ends up in the article (say a malicious PDF talked the build
    model into writing one) never runs, so it can't read a key in `localStorage`.
  - `'strict-dynamic'` lets those scripts load more (MathJax's parts from jsDelivr).
  - The same policy blocks `javascript:` URLs, which a model's chat reply could otherwise
    smuggle in through MathJax's `\href`.
  - Measured: a planted script, `javascript:` link and `onerror` handler were all blocked,
    while MathJax, symbol cards, chat and widgets worked.
  - **Opt-out per post**: `--trust-article-scripts` (build or upgrade) gives the article's
    own `<script>`s the nonce, for a post whose hand-written scripts the user trusts. The
    nonlinear-representation-dilemma walkthrough needs it for its proof animations.
    Without the flag, assemble warns and counts what the CSP will block. Trust carries
    over to later upgrades: an article script that carries the old page's own nonce was
    trusted at that build, since nobody could have known that nonce in advance. Old
    nonces are always stripped from the article before re-stamping.
  - **`--upgrade` never copies text into a nonced script.** The data lines
    (`window.__REFS__ = …;` and the others) are taken from the *last* match, must parse
    as JSON of the right kind, and are re-serialized (`grab_json`). Copied verbatim, an
    article sentence like `window.__REFS__ = {};evil();var a={};` was laundered into the
    nonced data script; this was measured, then fixed.
  - **Every other file in the posts folder is served `sandbox`ed** (a response header
    from the server): `build/sections/*.html`, figure SVGs, folder listings. Only a
    post's own `index.html` carries the page CSP, and these files share its origin, so an
    article link to a planted section or SVG would otherwise run its script with the
    post's localStorage. Measured: both were blocked, and the post's figures still load.
  - **Never write a `<script>` into the template as text that isn't meant to run.**
    `with_csp_nonce` stamps every `<script` it finds. Split such strings (`'<scr'+'ipt'`).
  - The menu at `/` gets the same policy as a header, with a fresh nonce per response.
- **Widgets**: five layers, measured in Chromium and Safari (above).
- **The chat models** have no shell or file tools: `claude -p --tools ""` (or only
  WebSearch/WebFetch with 🌐), and Codex runs read-only and ephemeral with everything but
  web search off.
- **Left as is, by choice**: with 🌐 on, a prompt-injected model could put the
  conversation into a fetch URL or search query. That needs the web toggle, which is off by
  default, and the chats are about public papers.

## Roadmap (not yet built)

Polish: a thread-switcher that's nicer than the list overlay, delete-thread,
multiple highlights per passage, and an optional "apply this rewrite to the post"
action. See `ROADMAP.md`.
