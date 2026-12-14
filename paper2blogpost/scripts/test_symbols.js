// Checks the template's symbol tagger (the P2B-SYMTAG block in assets/template.html) on real
// paper TeX: every formula of every post is tagged with a throwaway glossary that tags EVERY
// letter (Latin, Greek, bold, calligraphic, blackboard, hatted, indexed), then compiled with
// MathJax before and after. A formula that compiles cleanly before but not after is a bug.
// It also checks that tagging twice changes nothing (the page re-typesets tagged TeX).
//
//   NODE_PATH=~/.paper2blogpost/tools/node_modules node scripts/test_symbols.js [posts-root] [-v]
//   … node scripts/test_symbols.js --post <post-dir>     (check one post's glossary)
const fs = require('fs'), path = require('path');
const {mathjax} = require('mathjax-full/js/mathjax.js');
const {TeX} = require('mathjax-full/js/input/tex.js');
const {SVG} = require('mathjax-full/js/output/svg.js');
const {liteAdaptor} = require('mathjax-full/js/adaptors/liteAdaptor.js');
const {RegisterHTMLHandler} = require('mathjax-full/js/handlers/html.js');
const {AllPackages} = require('mathjax-full/js/input/tex/AllPackages.js');

const root = process.argv.slice(2).find((a, i, all) => !a.startsWith('-') && all[i - 1] !== '--post') || path.join(process.env.HOME, '.paper2blogpost/posts');
const verbose = process.argv.includes('-v');
const tpl = fs.readFileSync(path.join(__dirname, '../assets/template.html'), 'utf8');
const block = tpl.match(/\/\* P2B-SYMTAG-BEGIN[^]*?\*\/([^]*?)\/\* P2B-SYMTAG-END \*\//);
if (!block) throw new Error('no P2B-SYMTAG block in the template');
const p2bSymbolTagger = new Function(block[1] + '; return p2bSymbolTagger;')();

// A glossary that tags everything a paper might call a symbol.
const L = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('');
const greek = 'alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi rho sigma tau phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega'.split(' ').map(g => '\\' + g);
const entries = [];
for (const x of [...L, ...greek]) entries.push({tex: x}, {tex: `\\hat{${x}}`}, {tex: `${x}_i`}, {tex: `${x}^{(l)}`});
for (const x of L) entries.push({tex: `\\mathbf{${x}}`}, {tex: `\\boldsymbol{${x}}`}, {tex: `\\mathcal{${x}}`}, {tex: `\\mathbb{${x}}`});
for (const x of greek) entries.push({tex: `\\boldsymbol{${x}}`});
entries.push({tex: '\\lambda a'}, {tex: 'b/\\lambda'});
entries.push({tex: '\\mathrm{KL}'}, {tex: "x'"}, {tex: 'W_{\\mathrm{Tot}}'}, {tex: '\\nabla'}, {tex: '\\ell'});
const T = p2bSymbolTagger(entries);

// What gets tagged, on small cases (an error check can't see a wrong symbol being tagged).
{
  const U = p2bSymbolTagger([
    {tex: 'x'}, {tex: '\\mathbf{x}'}, {tex: 's_\\alpha'}, {tex: 'R'}, {tex: 'c'}, {tex: 'N', sections: ['sec-2']},
  ]);
  const keys = t => [...t.matchAll(/msym-(\d+)\}\{([^]*?)\}/g)].map(m => m[1]).join(',');
  const cases = [
    ['x + \\mathbf{x}', null, '0,1'],                 // scalar and vector told apart
    ['\\mathbf x', null, '1'],                         // unbraced form of the same symbol
    ['s_{\\alpha} + s_\\alpha', null, '2,2'],          // braced and bare subscripts
    ['\\mathbb{R}^d + R', null, '3'],                  // the R of \mathbb{R} is not R
    ["x' + x", null, '0'],                             // x prime is another quantity
    ['\\begin{array}{cc} c \\end{array}', null, '4'],  // column specs untouched
    ['\\text{max x} \\exp x', null, '0'],              // words and command names untouched
    ['N', 'sec-2', '5'], ['N', 'sec-3', ''], ['N', null, ''],   // a scoped entry stays in its section
  ];
  const V = p2bSymbolTagger([{tex: 'a'}, {tex: 'b'}, {tex: 'm'}, {tex: 'u'}, {tex: 'y'}, {tex: '\\alpha'}]);
  const more = [
    ['s - ab', '0,1'],                                 // letters side by side are a product
    ['\\alpha + \\alphaa', '5'],                       // a command doesn't run into a longer one
    ['a \\\\[2pt] b', '0,1'],                             // a line break's spacing is not p times t
    ['\\kern3mu y \\mkern-2mu \\hspace{1em}', '4'],    // a dimension is not m times u
    ['\\mathbf{ay} + y', '4'],                         // nothing inside a bold group is a plain letter
    ['\\mathrm{dyn}\\,\\operatorname{bum}', ''],        // nor inside upright words
  ];
  for (const [T_, t, sec, want] of [...cases.map(c => [U, ...c]), ...more.map(([t, w]) => [V, t, null, w])]) {
    const got = keys(T_.tag(t, sec));
    if (got !== want) { console.log(`WRONG TAGS for ${t} (${sec}): got [${got}], want [${want}]: ${T_.tag(t, sec)}`); process.exitCode = 1; }
  }
}

// --post <dir>: check ONE post's glossary with the real tagger: which entries match nothing,
// and which symbols in its math are left without a card (found by tagging what's left with
// the catch-all glossary above), with counts.
const unent = s => s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
const MATH = /\$\$([^]*?)\$\$|\$([^$]+?)\$|\\\(([^]*?)\\\)|\\\[([^]*?)\\\]/g;
const pi = process.argv.indexOf('--post');
if (pi > 0) {
  const dir = process.argv[pi + 1];
  const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8');
  const side = path.join(dir, 'build', 'symbols.json');
  const syms = fs.existsSync(side) ? JSON.parse(fs.readFileSync(side, 'utf8'))
    : JSON.parse(((html.match(/window\.__SYMS__\s*=\s*(\[.*\])\s*;/) || [])[1] || '[]').replace(/<\\\//g, '</'));
  if (!syms.length) { console.log(`${dir}: no glossary (build/symbols.json or window.__SYMS__)`); process.exit(1); }
  const R = p2bSymbolTagger(syms);
  const art = (html.split('</header>')[1] || '').split('id="references"')[0].replace(/<script[^]*?<\/script>/g, '');
  const hits = new Map(syms.map((_, i) => [i, 0])), left = new Map();
  // each formula with the id of the section it sits in (as the page's scoping sees it)
  const cuts = [...art.matchAll(/<section[^>]*\bid="([^"]+)"/g)].map(m => [m.index, m[1]]);
  for (const m of art.matchAll(MATH)) {
    const sec = (cuts.filter(([at]) => at < m.index).pop() || [])[1] || null;
    const out = R.tag(unent(m[1] ?? m[2] ?? m[3] ?? m[4]), sec);
    for (const k of out.matchAll(/msym-(\d+)\}/g)) hits.set(+k[1], hits.get(+k[1]) + 1);
    for (const k of T.tag(out.replace(/msym-/g, 'post-'), null).matchAll(/msym-(\d+)\}/g)) {   // only what the catch-all adds
      const tex = entries[+k[1]].tex; left.set(tex, (left.get(tex) || 0) + 1);
    }
  }
  const unused = syms.filter((_, i) => !hits.get(i)).map(e => e.tex + (e.sections ? ` [${e.sections}]` : ''));
  const sum = [...hits.values()].reduce((a, b) => a + b, 0);
  console.log(`${path.basename(dir)}: ${syms.length} glossary entries, ${sum} symbols tagged.`);
  console.log(unused.length ? `Entries that match nothing (${unused.length}): ${unused.join(', ')}` : 'Every entry matches.');
  const top = [...left].sort((a, b) => b[1] - a[1]);
  console.log(top.length ? `Symbols left without a card (×count): ${top.map(([t, n]) => `${t} ×${n}`).join(', ')}`
    : 'No symbol is left without a card.');
  process.exit(0);
}

// every formula of every post's article, HTML entities decoded
const formulas = [];
for (const d of fs.readdirSync(root)) {
  const f = path.join(root, d, 'index.html');
  if (!fs.existsSync(f)) continue;
  const html = fs.readFileSync(f, 'utf8');
  const art = (html.split('</header>')[1] || '').split('id="references"')[0].replace(/<script[^]*?<\/script>/g, '');
  for (const m of art.matchAll(MATH)) {
    const tex = unent(m[1] ?? m[2] ?? m[3] ?? m[4]);
    formulas.push({post: d, tex, display: m[1] != null || m[4] != null});
  }
}

// TeX the corpus lacks but papers use: macro arguments written without braces.
for (const tex of ['\\frac{1}N', '\\frac ab', '\\frac1N x', '\\sqrt N', '\\sqrt[n]x', '\\binom nk', '\\tfrac\\alpha\\beta',
                   '\\dfrac{a}b', 'x^N_i', '\\hat x', '\\vec v + v', '\\overset a b', '\\underset{x}\\max', '\\stackrel a =',
                   '\\mathbf x_i', 'f\'(x)', '\\left( x \\middle| y \\right)', 'e^{2st/\\tau}', '\\lambda a', 'b/\\lambda'])
  formulas.push({post: '(synthetic)', tex, display: false});

const adaptor = liteAdaptor();
RegisterHTMLHandler(adaptor);
const doc = mathjax.document('', {InputJax: new TeX({packages: AllPackages}), OutputJax: new SVG({fontCache: 'none'})});
// The TeX error of a formula (it renders as a red merror on the page), or null.
let lastSize = '';
function bad(t, display) {
  let out;
  try { out = adaptor.outerHTML(doc.convert(t, {display})); } catch (e) { return String(e.message || e); }
  const svg = out.match(/<svg[^>]*>/)[0];
  lastSize = ['width', 'height', 'style'].map(k => (svg.match(new RegExp(` ${k}="([^"]*)"`)) || [])[1]).join(' ');
  if (!out.includes('data-mml-node="merror"')) return null;
  return (out.match(/data-mjx-error="([^"]*)"/) || [, 'merror'])[1];
}

let broken = 0, tagged = 0, drift = 0, already = 0, moved = 0;
for (const f of formulas) {
  const out = T.tag(f.tex, null);
  if (out !== f.tex) tagged++;
  if (T.tag(out, null) !== out) { drift++; if (verbose || drift <= 5) console.log(`NOT IDEMPOTENT [${f.post}] ${f.tex}`); }
  const before = bad(f.tex, f.display), sizeBefore = lastSize;
  if (before) { already++; continue; }
  const after = bad(out, f.display);
  if (after) { broken++; if (verbose || broken <= 25) console.log(`BROKEN [${f.post}] ${after}\n   in:  ${f.tex}\n   out: ${out}`); continue; }
  if (lastSize !== sizeBefore) { moved++; if (verbose || moved <= 10) console.log(`LAYOUT CHANGED [${f.post}] ${sizeBefore} -> ${lastSize}\n   in:  ${f.tex}\n   out: ${out}`); }
}
console.log(`${formulas.length} formulas in ${new Set(formulas.map(f => f.post)).size} posts; ${tagged} gained tags; `
  + `${already} already failed before tagging; ${broken} broken by tagging; ${moved} drawn at a different size; ${drift} not idempotent.`);
process.exit(broken || moved || drift || process.exitCode ? 1 : 0);
