# paper2blogpost — roadmap

Running log of what's shipped and what's queued, so requested features don't get lost.

## Shipped

- **Security pass** (2026-12-19):
  - **The chat server only answers its own pages**: Host check (against DNS rebinding),
    Origin / `Sec-Fetch-Site` on every `/__chat/` call, and JSON-only POSTs. Before, any
    website could start chat runs on the reader's account, and a rebinding site could
    read the whole chat history. A cross-origin page in Chromium deleted a highlight
    through the old server; the new one refuses it.
  - **Reference popups use the `claude` login** through the server, so no API key in the
    browser; the key is only a fallback with no server.
  - **A nonce CSP on every post** (stamped by `assemble.py` before the article goes in)
    and on the menu, so only the template's scripts run. A planted script,
    `javascript:` link and inline handler were blocked. Other files in the posts folder
    are served sandboxed. `--upgrade` re-serializes its data lines so article text
    can't be laundered into a nonced script. `--trust-article-scripts` opts a post's own
    scripts in (the nonlinear walkthrough's animations).
  - **The widget sandbox verified in Safari 26.6** (Trusted Types supported, no leaks;
    the unprotected control page leaked there as in Chromium).
- **Figures and interactive widgets in the chat** (2026-12-19): Claude and GPT can answer
  with a ` ```widget ` block (HTML/SVG/JS) that the chat draws in a sandboxed frame:
  scripts only, an opaque origin and a no-network CSP. A preloaded `P2B.plot` /
  `P2B.slider` helper means models write plot(f, range) instead of placing pixels. Frames
  follow the page's theme (dark mode too), size themselves, and come back with the
  thread. The instructions are sent only when the page can draw widgets. Verified:
  Sonnet and GPT each drew a slider plot. The sandbox has five layers, measured against
  a local listener in headless Chromium: before the fix, self-navigation and WebRTC
  (direct, and via nested srcdoc frames) leaked; after it, nothing did. That fix is the
  page's `frame-src 'none'`, WebRTC constructors removed, and a Trusted Types policy that
  refuses frame markup. Safari not yet measured. See chat-mode.md, "what the sandbox
  stops".
- **OpenAI models in the chat** (2026-12-19): the model picker gains an "OpenAI" group
  (the newest of each GPT family the Codex CLI lists), run through `codex exec` with the
  reader's ChatGPT sign-in: no API key. Grounded by a `chat/AGENTS.md` twin of `CLAUDE.md`;
  every tool but web search switched off; ephemeral runs, so turns are replayed from
  `threads.json`, and a thread can switch between Claude and GPT mid-conversation without
  either losing the earlier turns (`sessionTurns`). Verified: GPT → Haiku → GPT in one
  thread all kept the context; web search shows its pills; display math renders.
- **Symbol hover cards** (2026-12-14): every symbol in the math defines itself. Hovering
  it (tapping on touch screens) shows a card with the symbol, its defining formula and one
  sentence. Inspired by world-lab's "every symbol defines itself" pages. The skill writes
  `build/symbols.json` (tex, also, def, words, optional section scope for letters that
  change meaning). Assembly inlines it as `window.__SYMS__` and warns about entries that
  match nothing; `--upgrade` carries it over or takes a newer `build/symbols.json`. A
  MathJax preFilter tags the symbols at render time, so the stored TeX stays clean.
  `scripts/test_symbols.js` checked the tagger, with a glossary that tags every letter, on
  all 3,459 formulas of the 30 posts plus 20 hand-written edge cases (unbraced macro
  arguments). None broke, none was drawn at a different size, and tagging twice changed
  nothing. Its `--post <dir>` mode checks one post's glossary: entries that match nothing,
  and symbols left without a card. Tested in the browser on Saxe et al. (65
  entries, 279 symbols tagged, the scoped `u`/`E`/`a` correct per section): mouse hover,
  touch tap, dark mode, and the equation "ask" click still working. Saxe keeps its glossary
  as the demo; the other 29 posts have none yet, and each needs one written to get cards.
- **Remove highlights; reference popups on Sonnet 5.5** (2026-12-14): each highlight's hover
  popup (chat / definition / rewrite) gets a quiet "Remove highlight" button; new
  `POST __chat/unhighlight` deletes the definition/rewrite, or switches a chat's highlight
  off while keeping the conversation. Reference popups moved from Haiku 5.5 to
  `claude-sonnet-5-5` (effort low — it 400s on disabled thinking — `web_search_20260318`,
  refusal fallbacks with a no-beta retry, `pause_turn` resume). The popup API change is
  untested live (no API key on this machine).
- **App icon** (2026-12-14): "math to prose" — a cream page on ink whose Σ turns into flowing
  terracotta lines. `assets/icon/make_icon.py` (Pillow) renders it; the server embeds a 180 px
  PNG and serves it as `/apple-touch-icon.png` + favicon, linked from the menu, so Safari's
  "Add to Dock" uses it instead of a "P" monogram. (An existing Safari web app can't be
  re-iconed from outside — macOS lets only Safari modify it — so re-add it.)
- **Sort the posts menu** (2026-12-14): a "Sort by" control on the menu at `/` — date
  created, date modified, first author, last author, paper title, publication date; a
  direction toggle (newest/oldest, A→Z/Z→A); choice kept in localStorage; each card shows
  the active key's value; posts missing a value sort last. "Modified" tracks a content
  fingerprint in `<root>/.menu-dates.json` because `--upgrade` rewrites every index.html
  (all 29 had the same 2026-11-18 mtime). Author/date parsing reworked into
  `authors_list` / `published_of`, which also fixed the byline for posts whose citation
  isn't inside the link (zhong-clock-and-pizza showed "arXiv:2306.17844"). meta.json can
  override `authors` / `published`; the Fel post got its full 26-author list.
- **Picker shows the CLI's current models; Haiku 5.5 / Fable 5.2** (2026-11-18): the
  picker was hard-coded to "Haiku / Sonnet / Opus" with no versions. The server now asks
  the installed CLI what each alias means: it spawns `claude -p --model <alias>`, reads the
  stream-json `init` event (it names the resolved model before any API request), and kills
  it, taking ~0.5 s and zero tokens. `GET …/__chat/models` serves the list, cached for an hour so
  a `claude update` shows up without a restart, and warmed at startup. The picker labels
  options from it ("Fable 5.2 / Opus 5.5 / Sonnet 5.5 / Haiku 5.5", exact id on hover)
  but still sends aliases, so remembered choices survive updates; Fable is new to the
  picker. On CLI 2.1.325 the aliases had moved on: `haiku` → `claude-haiku-5-5`, `fable` →
  `claude-fable-5-2`. Haiku 5.5 accepts effort (tested low/high), so the blanket
  "drop effort for haiku" rule became `rejects_effort()`, which goes by the resolved id
  (only Haiku 4.5 and older). Reference popups (reader's key, direct API) moved from
  `claude-haiku-4-5` to `claude-haiku-5-5` (~10× cheaper), with `thinking: disabled`
  because Haiku 5.5 thinks by default and thinking eats the small `max_tokens`; they stay
  on `web_search_20250305` (Haiku isn't on the `_20260209` list). That popup request is
  untested against the live API (no API key here). Server reinstalled; all 29 posts
  upgraded; picker verified live.
- **Phone copies (read-only) in iCloud Drive** (2026-10-08): `scripts/export_phone.py`
  writes one self-contained, JavaScript-free HTML file per post into
  `iCloud Drive/paper2blogpost/`, for the iPhone Files app (whose HTML preview most
  likely doesn't run scripts). Math is pre-rendered to SVG by MathJax 3 under Node
  (`phone_render.js`, same delimiters as the page), parsed with **jsdom**, since MathJax's
  lite parser crashed on a post with a stray closing tag that browsers forgive. Figures are
  inlined as data URIs, scripts are stripped, the scroll-reveal sections are forced
  visible, the JS-only UI is hidden, and the reference-list URLs are linkified statically.
  Inline formulas wider than 30ex get their own sideways-scrolling box. A ~470px inline
  formula made one post 527px wide on a 375px screen; that bug is in the live template too,
  but the export fixes it there. Brave's headless mode hung even on a trivial page, so the
  export doesn't use a browser. Verified at 375px: all 23 posts exactly screen-width, 0
  broken figures, 0 MathJax errors, no raw TeX left. Not yet tested on a real iPhone.
  Still open: the live template's wide inline math on phones (fold the `p2b-wide` rule
  into the template?).
  Follow-ups the same day: citations and cross-refs are `<a data-ref|data-target>` with no
  href (the page jumps via JS), so they did nothing in the Files app; the export now adds
  `href="#id"` to all 1,595 (only for targets that exist). Then **tap-to-preview**:
  `phone_render.js` pre-builds every popup the desktop shows on hover (reference text;
  figure / table / equation / theorem / footnote preview) as hidden bottom sheets at the end
  of the page. First attempt: show them with CSS `:hover`, relying on iOS's
  first-tap-is-hover. That works in Safari, but **not in the Files preview** (tested on the
  user's iPhone). Final version: each link becomes a `<label>` for a hidden radio button,
  and `.p2b-r:checked + .p2b-pop` shows the sheet. This uses native form controls, no JS and
  no hover. One radio group means one sheet at a time. The sheet has "Jump to … ↓" (the
  link's old job) and ✕ (checks a "none" radio), and a best-effort `:has(:target)` rule
  closes it after jumping. Desktop-verified (tap opens without scrolling, a second sheet
  replaces the first, ✕ closes, Jump lands + closes); iPhone still to confirm. Files roughly
  double in size (each referenced figure is copied into its sheet): 0.8–6.4 MB.
- **Chat models track the CLI → Sonnet/Opus 5.5** (2026-10-04): audit of "are the chat's
  models up to date?". The picker sends aliases (`haiku`/`sonnet`/`opus`), which resolve
  *inside the `claude` binary the server spawns*. That was CLI 2.1.268, whose aliases still
  meant the previous generation (`sonnet`→`claude-sonnet-5`, `opus`→`claude-opus-5`).
  Pinning the new ids was no way around it: `claude-opus-5-5` returned API 400 ("2.1.280 or
  newer is required"). After `claude update` (→ 2.1.289) every alias is current. Define and
  Rewrite were also hard-pinned to `claude-sonnet-5` (and the hover summary to
  `claude-haiku-4-5`); all three now use the aliases, so one `claude update` keeps every
  feature current. The spawned CLI also gets `stdin=DEVNULL` (newer CLIs otherwise wait ~3s
  for piped input when stdin is an open non-TTY). Reference popups (reader's own key,
  `claude-haiku-4-5` + `web_search_20250305`) were already current. Verified from the
  `model` field of each run's own session transcript, through a scratch server: rewrite and
  define → `claude-sonnet-5-5`, picker opus → `claude-opus-5-5`, summary →
  `claude-haiku-4-5-20251001`; every picker effort (low…max) runs on Sonnet/Opus 5.5.
  Server-only (`--install`, done); no post upgrade needed.
- **Markdown tables in chat replies** (2026-07-15): `mdLite` had no table rule, so GFM
  tables showed as literal pipes. New `mdTables` pass: header line + delimiter line
  (`|---|:--:|--:|`) + body lines → `<table class="md-table">` in a sideways-scrolling
  wrapper (bubbles are narrow); leading/trailing pipes optional, `\|` is a literal pipe,
  `:--`/`:-:`/`--:` set alignment. Runs AFTER math/link protection so a `$|x|$` in a cell
  or a `|` in a URL can't be mistaken for a column; emitted with no whitespace between
  tags (the bubble is `white-space:pre-wrap`) and swallows the newlines hugging the block,
  like display math. Cell contents still get bold/code/links/MathJax. Verified with the
  real extracted function in node (alignment, no-outer-pipes, pipe-in-math, escaped pipe,
  lone "a | b" line NOT a table, back-to-back tables, link in cell) and in-browser (renders
  in a bubble, math typesets inside cells, 5-column table scrolls sideways). Template-only;
  all 13 store posts re-upgraded.
- **Math renderer: CHTML → SVG, serialized typesetting, chat headings** (2026-07-14):
  three rendering fixes found from one report ("text inside chat LaTeX looks vertically
  wobbly; `#` headers sometimes don't render").
  (1) **The wobble**: the template loaded `tex-mml-chtml.js` while configuring
  `svg:{fontCache:'global'}` — the SVG config was silently ignored and everything rendered
  **CHTML**, which lays out each glyph as HTML text with em-based offsets that round to
  device pixels *per glyph* at fractional font sizes (chat bubbles are 14.5px) → uneven
  baselines in `\text{…}`. Swapped the loader to `tex-svg.js` (whole formula = one
  geometric SVG, uniform scaling, no webfont dependency). Bonus: display math in bubbles
  used to clip mid-formula under CHTML; under SVG it scrolls properly.
  (2) **NaN-sized math** (found while verifying): restoring a chat thread fired one
  unchained `typesetPromise` per message; MathJax's metric probing is stateful and the
  concurrent burst emitted `viewBox="0 -1073 NaN NaN"` SVGs that rendered ~5,000px tall
  (a thread's scroll height hit 142k px). All page typesetting now funnels through ONE
  serialized queue in `mjTypeset` (chat `typesetMath` delegates to it), and any math that
  still comes out NaN-sized is self-healed by re-typesetting from its TeX source
  (`item.rerender()` demonstrably does NOT work — it reuses the corrupted metrics).
  (3) **Headings**: `mdLite` had no `#` rule, so markdown headers showed literal hashes.
  Added a heading pass (`#`–`######` → modest bold block lines, depth capped at 3 sizes) —
  it must run BEFORE math protection, since the display-math stash swallows the newlines
  around `$$…$$` and would glue a following heading onto the previous line (caught by the
  node test). Verified end-to-end: article + chat both `jax="SVG"`, 0 NaN SVGs after a
  fresh history restore (scrollHeight 142,455 → 6,279), headings render, `\text{Multinomial}`
  sits on one even baseline, wide display math scrolls in the bubble. All 13 posts in the
  central store re-upgraded.
- **Rewrite = a hover annotation, not an auto-chat** (2026-07-14): "Rewrite for clarity"
  used to open a chat and auto-send the rewrite. Now it mirrors Define: no chat opens —
  it produces the clearer version, marks the selection in **violet** (vs teal Ask /
  terracotta Define), and **hovering** shows it; **clicking** the highlight starts a *new*
  chat seeded with that passage (reopens on later clicks). Nothing is sent unless you
  click. New server endpoint `POST/GET …/__chat/rewrite[s]` + `rewrites.json` store
  (parallel to definitions); fixed Sonnet 5 / medium, no web. A `markForAnchor` helper +
  a broadened `[data-thread]` guard mean a passage that's both rewritten and chatted shows
  one mark (the rewrite mark carries the thread) instead of two overlapping highlights.
  Verified end-to-end in-browser against a live server: real rewrite call (no chat opens),
  violet highlight + hover popup, click seeds a passage chat with zero auto-sent messages,
  and persistence across reload.
- **Posts menu shows the paper's authors** (2026-07-02): each landing-page card now carries
  a muted author byline under the title. The server extracts it from the post's hero `.meta`
  line (`authors_from_meta` in `chat-server.py`) — the citation link holds
  `Authors, <em>Title</em>, Venue`, so authors = the text inside the first `<a>` up to the
  title (an `<em>`/`<i>`, or a quoted title when there's no italic, as one post has), with
  long lists collapsing to "First, Second, Third et al." Verified against all 8 real posts
  (incl. the no-`<em>` one) and in-browser. `authoring.md`'s `meta_html` spec now documents
  the `Authors, <em>Title</em>, Venue` ordering the byline relies on.
- **Fix: chat showed raw markdown for links** (2026-07-02): `mdLite` rendered code, bold,
  italic and math — but had **no link rule**, so replies showed literal `[text](url)`. Very
  visible once the web toggle started working, since search answers come back with a
  `Sources:` list. Added a link pass (markdown `[text](url)` **and** bare URLs, with
  trailing sentence punctuation kept out of the href), stashed like math so the emphasis
  passes can't mangle a href and the bare-URL pass can't double-link one. **Only
  http(s)/mailto are linkified — never `javascript:`/`data:`** — and quotes are excluded
  from the URL charset *and* escaped in the href, since `esc()` escapes `& < >` but not
  quotes; with the bot now reading fetched pages, a hostile page must not be able to smuggle
  a scripted link or break out of the attribute. Links get `target="_blank"
  rel="noopener noreferrer"` and bubble-aware styling (teal in bot, white on the teal user
  bubble, long URLs wrap). Verified against the real extracted `mdLite` in node (markdown
  links, bare URLs, `javascript:`, `data:`, attribute-breakout, math/bold/italic
  regressions) plus an in-browser styling check. Also applies to the definition and
  thread-summary popups, which share `mdLite`.
- **Fix: the 🌐 Web toggle never actually searched** (2026-07-02): the server passed
  `--tools "WebSearch,WebFetch"`, which only makes a tool **available** — it does *not*
  grant permission to run it. In headless `-p` there's no prompt to approve the call, so it
  was denied and the model replied *"I need permission to search the web."* The toggle
  looked on; nothing searched. Fix: also pass **`--allowedTools "WebSearch,WebFetch"`**
  (pre-approves exactly those two). This silently broke **Define's tier 2** as well — its
  "follow a nearby citation and define from that reference on the web" step runs with
  `internet=True`, so it could never reach the web and quietly degraded to the from-memory
  tier. Reproduced the denial and verified the fix both via the CLI and through the
  server's own `run_claude` (WebSearch invoked, real sourced answer, no refusal).
  **Requires `chat-server.py --install` to take effect** (the LaunchAgent runs a copy).
- **Cross-reference auto-linker + stricter linking rules** (2026-07-02): posts were missing
  internal links — prose said "Theorem 20" / "Definition 3" without linking to the box.
  Root cause was examples-bias: every cross-ref example in `SKILL.md`/`authoring.md` named
  only Figure/Eq./Table, so formal statements read as ordinary prose; there was no
  deterministic id rule (making forward references unsafe to write, since the box comes in a
  later section), and no cross-ref self-check. Fixes: (1) `assemble.py` gained a
  deterministic **auto-linker** that wraps any unlinked "Kind N" mention **when its target
  id exists** — guarded so it never touches attributes (`alt="Figure 2"`), a box's own
  label, headings, code, or existing links; tolerant of both `lem-`/`lemma-` id styles;
  idempotent; runs on `--upgrade` too, so old posts get retro-fixed. (2) `authoring.md` +
  `SKILL.md` now lead with formal-statement examples, a **deterministic id table**
  (Theorem 4 → `thm-4`, Definition 2.1 → `def-2-1`), an explicit **"link forward references
  too"** rule, and a cross-ref self-check mirroring the citation one. Measured honestly on
  the causal post: the model already linked 18/21 (86%) of formal refs that *have* a box;
  the auto-linker closes the remaining 3 to 100% (browser-verified: an auto-added
  "Theorem 20" link hover-previews its box). 23 further mentions point at statements the
  model never boxed — unlinkable by any post-pass; that's what the stricter "box every
  statement, give it an id" rule targets.
- **Reference summaries cached per-reference, not per-citation** (2026-07-02): "What is
  it about?" used to key its *whole* cached blob (summary + relevance) by the citation's
  surrounding passage — so the same work cited in N places re-ran the full web-search
  summary N times. Split the cache: the **summary** ("what is it about") is keyed **per
  reference** and reused everywhere (generated once); only the **relevance** ("why it's
  here") stays keyed **per citation site**. A known reference cited again shows its summary
  instantly and generates just the location note via a cheap **no-web-search** call
  (`generateRelevance`); with no key or on error it degrades to summary-only (the note is
  never a blocker). Verified in-browser: two different citation sites of a 10×-cited ref
  reuse one summary with no re-prompt, and the note fails gracefully to summary-only.
  (`references/reference-popups.md` updated.)
- **CLAUDE.md "auto-generated" banner** (2026-07-02): the per-post `chat/CLAUDE.md` (the
  derived grounding doc = GUIDE + `paper.md`, rebuilt on every server start) now leads with
  an HTML-comment banner saying it's auto-generated and to edit `paper.md` instead — so a
  curious person browsing the `chat/` folder sees the source/derived relationship. (The
  duplication with `paper.md` is deliberate: a tool-less `claude -p` can't read `paper.md`,
  so the text must live in the auto-loaded `CLAUDE.md`; `paper.md` is the stable source, the
  server-owned `CLAUDE.md` is a regenerable cache that lets the GUIDE evolve across posts.)
- **Menu redesign + back-link, chat-message LaTeX, TOC reclaims space** (2026-07-02):
  three reading/navigation polishes. (1) The server's **landing page** was redesigned from
  a plain list into a warm menu that matches the posts (serif header, cards with each
  post's title + dek + a "Summary" badge for concise posts, hover arrows, light/dark) —
  `chat-server.py` now extracts title/dek/mode via `_meta_of`; each post also gained a
  **"← Posts"** link (in the top-right controls, shown only when served via `body.chat-on`)
  to jump back to that menu. (2) **The reader's own chat messages now render LaTeX**
  (`$…$` / `$$…$$`), not just the replies — the math-protection was factored into a shared
  `protectMath()`, replies use `mdLite` (markdown+math) and user messages a new `mdMath`
  (math only, so literally-typed text isn't markdown-mangled). (3) **Collapsing the TOC now
  hands its space to the reading column** — `body.toc-collapsed main` widens from
  `--maxw` (720) to `--maxw-wide` (864), and the chat-squeeze left guard drops to 0 when
  the TOC is hidden (no sidebar to clear). Verified in-browser (light+dark, 1200px):
  redesigned menu, back-link (`href="/"`), user-bubble math (block + inline, white on
  teal), and the column measurably widening 720→864 on collapse.
- **Click an equation → ask/define it** (2026-07-02): rendered MathJax is an unselectable
  SVG, so instead of fighting selection, a **click** on any display `<div class="equation">`
  opens the select-bubble (Ask + Define; "Rewrite" hidden — meaningless for math). It hands
  Claude the equation's **exact LaTeX**, not a lossy scrape: each equation's source is
  snapshotted into `data-tex` *before* MathJax swaps it for the SVG (synchronously, since
  MathJax loads later). An Ask thread seeds with the equation shown rendered + an
  "Equation N · Jump ↗" backlink, and on send marks the equation with the same teal
  highlight as a passage (reopen-on-click, hover-summary all work — the highlight classes
  were generalized from `mark.q-highlight` to `.q-highlight` so a block element can carry
  them, anchored by the equation's `id`); Define tags it terracotta. Only active when the
  chat server is live (a "💬 ask" hint shows on hover; `body.chat-on`); plain copies stay
  static. Display equations only (inline `$x_i$` deferred). Verified end-to-end against the
  live server: `data-tex` captures exact LaTeX (boldface `\mathbf{x}_i` preserved), bubble
  shows Ask+Define only, Ask opens a thread with the rendered equation + backlink + an
  "Ask about this equation…" placeholder, the block highlight renders (teal tint + underline).
- **Chat-ready by default** (2026-07-02): `assemble.py` now auto-writes the chat grounding
  text (`build/text/full.txt` → `<post>/chat/paper.md`, always the *full* paper even for a
  concise summary) as part of assembly. Combined with the central store, a post is
  chat-ready the instant it's built — step 7 collapsed from "copy + ground + install" to a
  one-time server `--install`, nothing per post.
- **Central post store + convenience symlink** (2026-07-02): every post is now built
  into one fixed store, `~/.paper2blogpost/posts/<slug>-blogpost/`, instead of landing
  wherever the skill happened to run. That store *is* the chat server's default `--dir`,
  so a post is "born" where the server already looks — the old "copy the finished post
  into `~/paper-blogposts/`" step is gone. A best-effort symlink (`scripts/publish.py`)
  is dropped in the working dir (`./<slug>-blogpost` → the central copy) so you can still
  open it from where you were; the symlink is never load-bearing (figures, chat,
  assembly, `--upgrade` all run off the real path), and on a system that can't symlink
  (e.g. Windows w/o Developer Mode) it degrades to a small HTML redirect + a printed
  path. If the working dir is a git repo, the pointer name is added to `.gitignore` (it
  targets an absolute `$HOME` path, so it shouldn't be committed). Name collisions in the
  store are surfaced to the user (overwrite / rename / cancel) rather than silently
  clobbering. `assemble.py` now `mkdir`s its `--out` parent so it can write anywhere.
  **Migration:** the default root moved from `~/paper-blogposts` → `~/.paper2blogpost/posts`;
  an existing post under the old root must be `mv`d over, and the LaunchAgent re-installed
  (`chat-server.py --install`) to pick up the new `--dir`. Verified end-to-end: assemble
  into the store, figures/refs materialized beside `index.html`, symlink published +
  idempotent + non-clobbering + git-ignored, figures resolve through the symlink, and the
  Windows fallback path.
- **Concise ("summary") mode** (2026-07-02): a second kind of post from the same
  pipeline — a short, colloquial, LessWrong-style *summary* (roughly a quarter to a
  third the length) instead of a complete translation, for when you want the gist
  without reading the whole paper. Same extraction, HTML conventions, assembly, and
  *all* the interactive features (reference popups, cross-refs, Define, sidebar chat) —
  the difference is purely editorial: keep the core narrative, key results with their
  numbers, the two or three figures that carry the story, and the load-bearing
  equations (notation still exact); cite fewer works inline but keep the *full*
  bibliography; open with a **TL;DR key-takeaways box**. A **"Summary" badge** + *"The
  short version"* eyebrow mark the hero, driven by a `body.concise` class the assembler
  adds (`--mode concise`, or `"mode":"concise"` in `meta.json`; `--upgrade` preserves
  it). Chat grounding stays the *full* paper text, so a reader of the summary can still
  ask the sidebar for the detail it left out. New `references/concise.md` (the deltas);
  `SKILL.md` gained a mode-selection step + an updated `description` that now triggers
  on "summarize this paper as a blog post" / "short / TL;DR / LessWrong-style version."
  Verified in-browser (light + dark): badge, eyebrow swap, TL;DR box, TOC excludes the
  TL;DR, inline math + citations still render; full/concise/meta-mode/upgrade round-trips
  all fill the body class correctly and idempotently.
- **LaTeX in every popup** (2026-07-01): all content popups now typeset `$…$` / `$$…$$` with
  MathJax, not just the Define one — the reference "What is it about?" summary (`#refpop`),
  cross-reference previews (`#xpop`), the definition popup (`#defpop`), and the chat-highlight
  summary (`#threadpop`). Shared `mjTypeset()` helper; summaries render via the math-aware
  `mdLite` path. Verified each popup renders an injected formula.
- **Chat-highlight hover summary** (2026-07-01): hovering a passage highlight shows a small
  popup with a one-line informal summary of that chat thread, plus a "Bottom line:" sentence
  if it reached a conclusion. Generated by Haiku and cached per thread (regenerated only when
  the message count changes); `GET …/__chat/summary/{tid}` + `Ctx.summarize_thread`.
- **Define dedup** (2026-07-01): before calling the LLM, `_define` checks whether the term was
  already defined — folding case, spaces, newlines, hyphens, and underscores (`_norm_term`) —
  and if so reuses that definition for the new selection instantly (`reused: true`, no call).
- **Collapsible table of contents** (2026-07-01): a `«` in the TOC hides it (slides off-screen
  + fades); a floating `☰ Contents` button brings it back. State remembered in localStorage;
  hidden on mobile as before.
- **LaTeX in Define popups** (2026-07-01): the Define lookup now emits LaTeX for formulas
  (`$…$` / `$$…$$`), and the definition popup renders it with MathJax (same math-aware
  `mdLite` + `typesetMath` path as the chat, re-placing after typeset). The server also
  repairs the common invalid-JSON case where the model leaves LaTeX backslashes unescaped
  (try raw parse → retry with lone backslashes doubled). Verified: defining "cosine
  similarity" renders its formula in the popup.
- **Footnote styling** (2026-07-01): the model already emits blog-style footnotes (a `<sup>`
  xref marker + a `<p class="footnote">` note near its reference), but the template never
  styled them, so they rendered at body size. Added `.footnote` (smaller, muted, left rule) +
  a shrunk `<sup>` marker, a "Footnote" hover-preview label, and authoring conventions.
  Because the markup already exists in posts, an existing post gets this fixed by `--upgrade`
  alone (no re-translation needed).
- **Theorem-environment boxes** (2026-07-01): first-class Definition / Theorem / Lemma /
  Proposition / Corollary / Proof / Remark / Example / Assumption / Claim / Conjecture boxes
  in the template — a colored left rule + bold label (style "C"), colour by family (terracotta
  = results, teal = foundations, grey = commentary), proofs with a ∎. They're cross-reference
  targets too (hover "Theorem 2.1" → preview, click → jump). Authoring conventions in
  `SKILL.md` + `authoring.md`. Replaces the old failure mode where a math paper's boxes were
  ad-hoc per-post CSS that vanished on any re-generation/upgrade. (Applies to *new* posts;
  an existing post needs re-translating to wrap its statements in the boxes.)
- **Exact-notation fidelity** (2026-07-01): the skill now explicitly insists that notation is
  *content, not formatting* — same glyphs, case, accents, sub/superscripts, and **weight**. A
  bold `$\mathbf{x}$` (vector/matrix) must never be flattened to the scalar `$x$`. Guidance
  added to `SKILL.md` (translate step + voice) and a full `references/authoring.md` subsection
  (`\mathbf`/`\boldsymbol`/`<strong>`, `\mathbb`/`\mathcal`/`\mathrm`, accents, `^\top`, wrap
  in-prose variables in `$…$`). Guides future runs; won't retro-fix already-flattened posts.
- **`assemble.py --upgrade`** (2026-07-01): re-skins an *already-assembled* post to the current
  template with no `build/` dir — extracts the filled content (TOC, hero, article, references,
  `__REFS__`/`__PAPER__`) off stable structural anchors, re-stitches into the latest template,
  backs up `index.html` → `.bak`. Lets old posts pick up template features (e.g. Define) in
  place. Verified: round-trip is content-lossless and repeated upgrades are idempotent.
- **Section-by-section translation** into colloquial register (not summary, not dumbed-down).
- **Pixel-faithful figure extraction** (region-render; handles caption-above *and* caption-below layouts).
- **Tables rebuilt as real HTML** (not screenshots).
- **References kept in full**, with hover popups.
- **Lazy, web-search-grounded reference summaries** — "What is it about?" calls Claude Haiku *with the `web_search` tool* so summaries are accurate for obscure/recent works instead of refusing. Reader's own key, cached in `localStorage`.
- **Scrollable popups**; **cross-reference hover previews** (figures/eqs/tables, click-to-jump).
- **Unique build dir per run** (fixed a parallel-run race condition).
- **Numbered citations** — always `[N]`, never author-year tokens, for clean prose. (Done 2026-06-28.)
- Design: translucent scroll-spy TOC, reading progress bar, light/dark, MathJax.
- **Multi-panel / multi-page figures** (2026-06-28): the extractor now recognizes "(a)/(b)…"
  sub-captions and links orphaned panels to the current figure even across pages (recovered
  Figure 3b *and* Figure 2b in the neuro paper), and clips crops against sub-captions so no
  caption strip leaks into the image.
- **Resizable, page-squeezing chat** (2026-06-28): drag the left grip to set the
  sidebar width; remembered. Opening/widening it *squeezes the page left* (reserves
  right-side `body` padding) instead of covering the article — the reading column's
  width is held constant; only its margins recompute. A left guard keeps the column
  clear of the TOC and that same guard caps the chat's max width
  (`vw − guard − column − gutter`); narrow viewports fall back to overlay.
- **Clickable reference links** (2026-06-28): DOIs / arXiv ids / URLs in the bibliography and
  popups become links that open in a new tab; refs without one get a Scholar "find ↗" link.
- **Bold reference titles** (2026-06-28): refs.json gains a verbatim `title` field; the popup
  and bibliography bold the title so a long reference list is easy to skim. (Future runs: the
  model emits `title`. Existing post: titles extracted via a one-off `claude` batch, 89/92.)

## Planned

### 1. Local Claude chat woven into the post

Decisions (locked): **CLI subprocess** (`claude -p`, the reader's Claude Code login — no
API key) · **sidecar** `chat/threads.json` storage · **sidebar chat first**, highlights next.

**Phase 1 — sidebar chat — ✅ DONE (2026-06-28).** `scripts/chat-server.py` (binds
127.0.0.1) serves the post and bridges an in-page collapsible sidebar to `claude -p`.
Grounded in the paper via a `chat/CLAUDE.md`; streams token-by-token over SSE; each thread
maps to a resumable `claude` session id; threads persist to `chat/threads.json` (verified:
resume survives server restarts). Quiets the user's env selectively (no MCP, persona
override of output style) — not `--bare`, which would force an API key. Chat UI is in every
post but hidden unless the server answers `/__chat/ping`. See `references/chat-mode.md`.

**Phase 2 — ✅ DONE (2026-06-28).** Verified end-to-end in the browser:
- **Select-text bubble** → **Ask** (opens a thread seeded with the passage as context) or
  **Rewrite for clarity** (Claude returns a clearer version). Either wraps the selection in a
  `<mark class="q-highlight" data-thread="…">` that stays as a trace; clicking it reopens that
  exact thread. Highlights persist via a `{quote, sectionId, start, length}` anchor and are
  re-applied on load (verified across a full reload).
- **Model + effort pickers** and a **🌐 Web internet toggle** in the chat header (per-message;
  effort auto-dropped for Haiku; web = `--tools "WebSearch,WebFetch"`). Dropped the
  "grounded… runs locally" subtitle.
- **Multiple chats**: `＋` new chat, `☰` history of all threads in the paper (passage/rewrite
  badges), switch between them.
- Fixed an async load-race (highlight-click had loaded two threads into one list) with a load token.
- Fixed a stuck-Send bug: SSE `keep-alive` meant the client read loop never ended, so the
  re-enable `finally` never ran — now the client breaks on the `{done:true}` event + the server
  sends `Connection: close`. And deferred highlight creation to send-time (a passage is only
  marked once a message is actually sent, not on opening the bubble).
- **Live agent-activity status** (2026-06-28): a pill shows what the agent is doing in
  real time — 💭 Thinking · 🌐 Searching the web *"query"* · 📑 Reading the results · 📖
  Reading · ⌘ Running a command · … — instead of a bare spinner. The server reads
  `claude`'s `stream-json` (`content_block_start` for the earliest thinking/tool signal,
  the consolidated `assistant` turn to add the tool's input as detail, `user` tool-results
  to show it's digesting them) and forwards each as a `{phase, icon}` SSE event; the pill
  clears when answer tokens begin. Verified end-to-end against a real web-search run.
- **Contained chat scrolling** (2026-06-28): `overscroll-behavior:contain` on the message
  and thread lists, so reaching the chat's top/bottom no longer scroll-chains the article.
- **LaTeX math in chat** (2026-06-28): replies render with MathJax — inline `$…$` and
  displayed `$$…$$` (the persona instructs the model to emit real LaTeX). `mdLite` protects
  math spans from the markdown passes; `typesetMath()` typesets each finished message
  (streamed-on-done + restored-from-history). Verified both paths render in the browser.
- **Masked API-key dialog** (2026-06-28): the 🔑 Key control no longer uses a plaintext
  `prompt()` — it's a `type=password` modal with a 👁 reveal toggle (Save/Clear/Cancel,
  Enter/Esc). The inline reference-popup key form was already masked.
- **Restart-stable thread ordering** (2026-06-28): chat threads are now timestamped with
  wall-clock `time.time()` in `save_turn` (the old in-process counter reset to 0 on every
  restart, so "open most recent" could open an older thread). Verified: a touched thread
  gets a real Unix timestamp and sorts to the top. Removed the now-dead `_counter`.
- **Passage backlink in chat** (2026-06-28): a passage-anchored thread shows a backlink bar
  at the top of the chat (the quote + **Jump ↗**) that smooth-scrolls the article to the
  passage and flashes it. Shown both for new select→Ask/Rewrite threads and passage threads
  reopened from history. Verified: bar renders the quote; Jump centers + flashes the mark.
- **Define (select-text → 3-tier lookup)** (2026-07-01): the selection bubble gains
  **Define** alongside Ask/Rewrite. A fixed **Sonnet 5 / medium** call (internet on) tries,
  in order: define from the paper (with a `paper_quote` locator) → follow a nearby citation
  and define from that reference on the web (URL / `[N]`) → define from memory. The term gets
  a distinct **terracotta** highlight (vs the teal chat ones); hovering shows a popup with the
  definition + a source link (jump-to-it-in-the-paper via fuzzy match since the article is a
  rewrite, open-the-reference, or "from general knowledge"). Persists per-post in
  `chat/definitions.json`. New server endpoints `POST/GET …/__chat/define[initions]`; the chat
  streaming loop was extracted into a shared `_run(stream_text=…)`. Verified end-to-end:
  memory + paper tiers, terracotta highlight, hover/dismiss/re-show, reload persistence, and
  the fuzzy jump locating the definition in the colloquial text.
- **History “← Back to current chat”** (2026-06-28): the thread-list overlay (which covers
  the header) gains a back row so you can return to the chat you were in without having to
  pick one. Default chat model set to **Sonnet** (was already the code default; documented).
- **One persistent multi-post chat server** (2026-06-28): replaced the per-post server with
  a single always-on server that serves a whole folder of posts (landing page at `/` lists
  them; each at `/<post>/`), with **lazy per-post state** (each post's own `chat/paper.md`
  grounding + `chat/threads.json`, created on first use). `--install` writes a macOS
  LaunchAgent so it auto-starts at login → set up once, then any post just works. The client
  now uses **relative** `__chat/…` URLs so it works wherever a post is mounted. Removes the
  per-html launch friction; setup spends no tokens (only chatting does). Verified single- and
  multi-post modes, the index, per-post grounding isolation, 404s, and in-browser relative
  pings. (Clears up the user's worry about "wasting tokens to set up chat per html" — setup
  is pure file I/O.)

**Phase 3 — polish (next).** Nicer thread switcher, delete-thread, multiple highlights per
passage, an "apply this rewrite to the post" action.

### 2. (more features to come)
