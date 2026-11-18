// The DOM half of export_phone.py: makes a post work with no JavaScript. Reads HTML on stdin,
// writes HTML on stdout.
//  1. Typesets every $…$ / $$…$$ / \(…\) / \[…\] into inline SVG, with the same delimiters
//     as the post template's MathJax config.
//  2. Pre-builds the popups for citations and cross-references (the page builds them with
//     JavaScript, on hover) and opens them on tap with a hidden radio button + CSS.
//   NODE_PATH=~/.paper2blogpost/tools/node_modules node phone_render.js  (needs mathjax-full@3 + jsdom) < in.html > out.html
const {mathjax} = require('mathjax-full/js/mathjax.js');
const {TeX} = require('mathjax-full/js/input/tex.js');
const {SVG} = require('mathjax-full/js/output/svg.js');
const {jsdomAdaptor} = require('mathjax-full/js/adaptors/jsdomAdaptor.js');
const {JSDOM} = require('jsdom');
const {RegisterHTMLHandler} = require('mathjax-full/js/handlers/html.js');
const {AllPackages} = require('mathjax-full/js/input/tex/AllPackages.js');

const input = require('fs').readFileSync(0, 'utf8');
// jsdom parses like a browser (forgives stray closing tags etc.); MathJax's lite parser doesn't.
const adaptor = jsdomAdaptor(JSDOM);
RegisterHTMLHandler(adaptor);

const tex = new TeX({
  packages: AllPackages,       // the browser autoloads packages on demand; here, load them all
  inlineMath: [['$', '$'], ['\\(', '\\)']],
  displayMath: [['$$', '$$'], ['\\[', '\\]']],
});
// 'local' font cache: each formula carries its own glyph paths, so no shared <defs> to lose.
const svg = new SVG({fontCache: 'local'});
const doc = mathjax.document(input, {InputJax: tex, OutputJax: svg});
doc.render();

let errors = 0;
for (const item of doc.math) {
  if (item.root && item.root.toString().includes('merror')) errors++;
  // Inline math can't wrap: a long formula would push a phone-width page sideways. Mark the
  // wide ones so the export's CSS gives them their own sideways-scrolling box.
  const svgEl = item.typesetRoot && adaptor.firstChild(item.typesetRoot);
  if (!item.display && svgEl && parseFloat(adaptor.getAttribute(svgEl, 'width')) > 30) {
    adaptor.addClass(item.typesetRoot, 'p2b-wide');
  }
}
const head = adaptor.head(doc.document);
adaptor.append(head, svg.styleSheet(doc));      // MathJax's own CSS (centering display math, …)

// ---- popups ----
const D = doc.document;
const pops = D.createElement('div');
pops.className = 'p2b-pops';
const rules = [];
const cssStr = v => '"' + v.replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"';
const strip = el => { el.removeAttribute('id'); el.querySelectorAll('[id]').forEach(e => e.removeAttribute('id')); return el; };

// Same content as the desktop popups (previewFor / the reference popup in the template).
function popupFor(t, link) {
  if (t.tagName === 'LI') return ['Reference ' + link.textContent.trim(), strip(t.cloneNode(true)).innerHTML];
  const lab = t.querySelector('.figlabel, .thm-label');
  if (t.tagName === 'FIGURE') {
    const img = t.querySelector('img');
    return [(lab ? lab.textContent : 'Figure').trim(), img ? strip(img.cloneNode(true)).outerHTML : strip(t.cloneNode(true)).innerHTML];
  }
  if (t.classList.contains('table-wrap')) {
    const tb = t.querySelector('table');
    return [(lab ? lab.textContent : 'Table').trim(), tb ? strip(tb.cloneNode(true)).outerHTML : ''];
  }
  if (t.classList.contains('equation')) return ['Equation', strip(t.cloneNode(true)).innerHTML];
  const c = strip(t.cloneNode(true));
  if (t.classList.contains('thmbox')) {
    const l = c.querySelector('.thm-label'); if (l) l.remove();
    return [(lab ? lab.textContent : 'Statement').trim(), c.innerHTML];
  }
  if (t.classList.contains('footnote')) {
    const b = c.querySelector('strong'); if (b) b.remove();
    return ['Footnote', c.innerHTML];
  }
  return ['Preview', c.innerHTML];
}

// No hover and no JavaScript in the iPhone Files preview — but native form controls work.
// Each link becomes a <label> for a hidden radio button; a checked radio shows the popup that
// follows it (`.p2b-r:checked + .p2b-pop`). One radio group, so only one popup is open; the
// popup's ✕ checks the "none" radio, and its "Jump" link does what the link used to do.
const radioFor = new Map();
pops.innerHTML = '<input type="radio" name="p2b-pop" id="pr-none" class="p2b-r" checked>';
let n = 0;
for (const link of [...D.querySelectorAll('a[data-ref], a[data-target]')]) {
  const kind = link.hasAttribute('data-ref') ? 'ref' : 'target';
  const id = link.getAttribute('data-' + kind);
  const t = D.getElementById(id);
  if (!t) continue;
  if (!radioFor.has(kind + id)) {
    const [label, inner] = popupFor(t, link);
    const rid = 'pr-' + (++n);
    radioFor.set(kind + id, rid);
    const r = D.createElement('input');
    Object.assign(r, {type: 'radio', name: 'p2b-pop', id: rid, className: 'p2b-r'});
    const box = D.createElement('div');
    box.className = 'p2b-pop';
    box.innerHTML = '<div class="p2b-pop-head"><span class="p2b-pop-label"></span>' +
      '<label class="p2b-close" for="pr-none">✕</label></div><div class="p2b-pop-inner">' + inner +
      '</div><div class="p2b-pop-foot"><a class="p2b-jump"></a></div>';
    box.querySelector('.p2b-pop-label').textContent = label;
    const j = box.querySelector('.p2b-jump');
    j.href = '#' + id;
    j.textContent = 'Jump to ' + (kind === 'ref' ? 'the reference' : label) + ' ↓';
    // tag the jump target, so CSS can close this popup once you've jumped (needs :has)
    box.dataset.for = id;
    pops.append(r, box);
    rules.push(`body:has([id=${cssStr(id)}]:target) .p2b-pop[data-for=${cssStr(id)}]{display:none !important}`);
  }
  const lab = D.createElement('label');
  lab.className = link.className;
  lab.htmlFor = radioFor.get(kind + id);
  lab.innerHTML = link.innerHTML;
  link.replaceWith(lab);
}
const done = radioFor;
if (done.size) {
  D.body.appendChild(pops);
  const st = D.createElement('style');
  st.id = 'p2b-pop-rules';
  st.textContent = rules.join('\n');
  D.head.appendChild(st);
}

process.stdout.write(adaptor.doctype(doc.document) + '\n' + adaptor.outerHTML(adaptor.root(doc.document)));
process.stderr.write(JSON.stringify({math: Array.from(doc.math).length, errors, popups: done.size}) + '\n');
