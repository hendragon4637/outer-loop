// Run: node own-tests/run.js   (from /tmp/g7arms/w4/out). No browser: logic + static + fake-DOM flow.
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
let pass = 0; const ok = (c, m) => { assert(c, m); pass++; console.log('ok  ' + m); };

// ---- static checks
ok(Buffer.byteLength(html) <= 80 * 1024, 'size <= 80KB: ' + Buffer.byteLength(html) + ' bytes');
ok(!/(https?:)?\/\/[a-z0-9.-]+\.[a-z]{2,}/i.test(html.replace(/<html lang/, '')), 'no external URL');
ok(!/<link|<img|@import|src=|fetch\(|XMLHttpRequest/.test(html), 'no link/img/src/fetch/XHR');
const ids = ['field-fullname', 'field-dob', 'field-postcode', 'field-consent', 'submit', 'status'];
ids.forEach(i => ok(html.includes(`data-testid="${i}"`), 'static hook ' + i));
ok(/<input type="checkbox"[^>]*data-testid="field-consent"/.test(html), 'consent is a checkbox');
['error-summary', 'error-fullname', 'error-dob', 'error-postcode', 'error-consent', 'success'].forEach(h =>
  ok(html.includes("'" + h + "'") || html.includes("'error-' + f"), 'dynamic hook in script ' + h));
['form', 'status', 'summary-slot', 'hint-dob', 'hint-postcode', 'fullname', 'dob', 'postcode', 'consent',
  'slot-fullname', 'slot-dob', 'slot-postcode', 'slot-consent', 'wrap-fullname', 'wrap-dob', 'wrap-postcode', 'wrap-consent']
  .forEach(i => ok(html.includes(`id="${i}"`), 'id present in HTML: ' + i));
ok(/<html lang="en">/.test(html) && /name="viewport"/.test(html), 'lang + viewport');
ok(/<label for="fullname"/.test(html) && /<label for="dob"/.test(html) && /<label for="postcode"/.test(html) && /<label for="consent"/.test(html), 'every control has a label');
ok(/<form id="form" novalidate>/.test(html), 'form novalidate (own messages)');

// ---- contrast of design tokens
const lum = h => { const c = [1, 3, 5].map(i => parseInt(h.substr(i, 2), 16) / 255).map(v => v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]; };
const cr = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
const [lightCss, darkCss] = html.split('prefers-color-scheme:dark');
const tok = css => Object.fromEntries([...css.matchAll(/--(\w+):(#[0-9a-f]{6})/gi)].map(m => [m[1], m[2]]));
[['light', tok(lightCss)], ['dark', tok(darkCss.split('</style>')[0])]].forEach(([n, t]) => {
  [['fg', 'bg', 4.5], ['muted', 'bg', 4.5], ['muted', 'panel', 4.5], ['fg', 'panel', 4.5], ['err', 'bg', 4.5],
   ['btnfg', 'btn', 4.5], ['border', 'bg', 3], ['focus', 'bg', 3], ['err', 'panel', 3]].forEach(([a, b, min]) => {
    const r = cr(t[a], t[b]); ok(r >= min, `${n} contrast ${a}/${b} ${r.toFixed(2)} >= ${min}`);
  });
});

// ---- extract script
const src = html.match(/<script>([\s\S]*)<\/script>/)[1];

// ---- fake DOM (just the APIs the script uses)
class E {
  constructor(tag, doc) { this.tag = tag; this.doc = doc; this.attrs = {}; this.kids = []; this.parent = null; this.l = {}; this.value = ''; this.checked = false; this.hidden = false; this.className = ''; this._t = ''; this.id = ''; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { c.parent = this; this.kids.push(c); return c; }
  get textContent() { return this.kids.length ? this.kids.map(k => k.textContent).join('') : this._t; }
  set textContent(v) { this.kids.forEach(k => k.parent = null); this.kids = []; this._t = String(v); }
  addEventListener(t, f) { (this.l[t] = this.l[t] || []).push(f); }
  fire(t) { const ev = { prevented: false, preventDefault() { this.prevented = true; } }; (this.l[t] || []).forEach(f => f(ev)); return ev; }
  focus() { this.doc.active = this; }
  all() { return [this, ...this.kids.flatMap(k => k.all())]; }
  get visible() { return !this.hidden && (!this.parent || this.parent.visible); }
}
function mkDoc() {
  const doc = { active: null, root: null };
  const mk = (tag, id) => { const e = new E(tag, doc); if (id) e.id = id; return e; };
  doc.createElement = t => mk(t);
  const body = doc.root = mk('body');
  const add = (tag, id, parent) => (parent || body).appendChild(mk(tag, id));
  add('div', 'summary-slot'); add('form', 'form'); add('div', 'status');
  ['fullname', 'dob', 'postcode', 'consent'].forEach(f => { add('div', 'wrap-' + f).className = 'field'; add('div', 'slot-' + f); add('input', f); });
  doc.byTestId = t => doc.root.all().find(e => e.attrs['data-testid'] === t && e.parent);
  doc.getElementById = id => doc.root.all().find(e => e.id === id && (e === doc.root || e.parent)) || null;
  // inputs carry static describedby like the HTML
  doc.getElementById('dob').setAttribute('aria-describedby', 'hint-dob');
  doc.getElementById('postcode').setAttribute('aria-describedby', 'hint-postcode');
  return doc;
}

const doc = mkDoc();
const validate = new Function('document', 'crypto', src + '\nreturn validate;')(doc, require('crypto').webcrypto);
const $ = id => doc.getElementById(id);
const submit = () => $('form').fire('submit');
const fill = (n, d, p, c) => { $('fullname').value = n; $('dob').value = d; $('postcode').value = p; $('consent').checked = c; };
const NOW = new Date(2026, 10, 3);

// ---- validate()
const v = (d, extra) => validate(Object.assign({ fullname: 'A B', dob: d, postcode: '12345', consent: true }, extra), NOW);
ok(Object.keys(v('27/03/1985')).length === 0, 'valid input has no errors');
ok(v('29/02/2024').dob === undefined, '29/02/2024 (leap) valid');
ok(v('29/02/2023').dob && /real date/.test(v('29/02/2023').dob), '29/02/2023 not real');
ok(/real date/.test(v('31/04/2000').dob), '31/04 not real');
ok(/real date/.test(v('00/01/2000').dob) && /real date/.test(v('10/13/2000').dob), 'day 00 / month 13 not real');
ok(/real date/.test(v('01/01/0000').dob), 'year 0000 not real');
ok(/in the past/.test(v('03/11/2026').dob), 'today is not in the past');
ok(v('02/11/2026').dob === undefined, 'yesterday is valid');
ok(/in the past/.test(v('01/01/2999').dob), 'future rejected');
['1985-03-27', '27-03-1985', '5/3/1985', '27/03/85', 'abc', '27/03/1985x'].forEach(x => ok(/DD\/MM\/YYYY/.test(v(x).dob), 'format rejected: ' + x));
ok(/Enter your date/.test(v('   ').dob), 'blank dob = enter message');
ok(v(' 27/03/1985 ').dob === undefined, 'dob surrounding spaces trimmed');
['1234', '123456', 'abcde', '12 345', '١٢٣٤٥'].forEach(x => ok(v('27/03/1985', { postcode: x }).postcode, 'postcode rejected: ' + x));
ok(!v('27/03/1985', { postcode: ' 12345 ' }).postcode, 'postcode trimmed');
ok(v('27/03/1985', { fullname: '   ' }).fullname, 'blank name rejected');
ok(v('27/03/1985', { consent: false }).consent, 'unticked consent rejected');
ok(Object.keys(validate({ fullname: '', dob: '', postcode: '', consent: false }, NOW)).length === 4, 'empty form = 4 errors');

// ---- fake-DOM flow
fill('', '', '', false);
let ev = submit();
ok(ev.prevented, 'submit default prevented (no reload)');
ok(doc.byTestId('error-summary'), 'summary shown');
['fullname', 'dob', 'postcode', 'consent'].forEach(f => ok(doc.byTestId('error-' + f), 'inline error ' + f));
ok(doc.byTestId('error-summary').all().filter(e => e.tag === 'a').length === 4, 'summary lists 4 links');
ok(doc.active === doc.byTestId('error-summary'), 'focus moved to summary');
ok(/4 problems/.test($('status').textContent), 'status: ' + $('status').textContent);
ok($('dob').getAttribute('aria-invalid') === 'true' && $('dob').getAttribute('aria-describedby') === 'err-dob hint-dob', 'dob aria-invalid + describedby error then hint');
ok($('consent').getAttribute('aria-describedby') === 'err-consent', 'consent describedby error');
doc.byTestId('error-summary').all().find(e => e.tag === 'a' && e.attrs.href === '#dob').fire('click');
ok(doc.active === $('dob'), 'summary link focuses the field');
ok(!doc.byTestId('success'), 'no success on failure');

// keep input, fix some, resubmit
fill('Jo Smith', '31/02/2000', '1234', true);
submit();
ok($('fullname').value === 'Jo Smith' && $('dob').value === '31/02/2000' && $('postcode').value === '1234' && $('consent').checked, 'typed values kept after failed submit');
ok(!doc.byTestId('error-fullname') && !doc.byTestId('error-consent'), 'fixed fields lose their error');
ok(doc.byTestId('error-dob') && doc.byTestId('error-postcode'), 'remaining errors still shown');
ok($('fullname').getAttribute('aria-invalid') === null && $('fullname').getAttribute('aria-describedby') === null, 'fixed field aria cleaned');
ok($('postcode').getAttribute('aria-describedby') === 'hint-postcode' || $('postcode').getAttribute('aria-describedby') === 'err-postcode hint-postcode', 'postcode describedby ok');
ok(doc.byTestId('error-summary').all().filter(e => e.tag === 'a').length === 2, 'summary now 2');
ok(/2 problems.*date of birth, postal code/.test($('status').textContent), 'status names fields');

fill('Jo Smith', '31/12/2000', '12345', true);
submit();
ok(!doc.byTestId('error-summary') && !doc.byTestId('error-dob') && !doc.byTestId('error-postcode'), 'errors gone after valid resubmit');
const s = doc.byTestId('success');
ok(s && s.visible, 'success shown');
const ref = doc.byTestId('reference').textContent;
ok(/^CP-[A-Z2-9]{4}-[A-Z2-9]{4}$/.test(ref) && /[A-Za-z0-9-]{6,}/.test(ref), 'reference: ' + ref);
ok(/Application sent/.test($('status').textContent) && $('status').textContent.includes(ref), 'status announces success + ref');
ok(doc.active === s, 'focus moved to confirmation');
ok($('form').hidden === true, 'form hidden after success');

// start over
s.all().find(e => e.tag === 'button').fire('click');
ok($('fullname').value === '' && !$('consent').checked && !$('form').hidden, 'start over clears and shows form');
ok(/Form cleared/.test($('status').textContent) && /name, date of birth, postal code and agreement/.test($('status').textContent), 'start over reports what it cleared');
ok(!doc.byTestId('success') && doc.active === $('fullname'), 'success removed, focus on first field');

console.log(`\nALL ${pass} CHECKS PASSED`);
