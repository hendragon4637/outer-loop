// AQ-005 supplementary probe: focus visibility, control labels, content/structure. Offline, deterministic.
// Usage: node probe_extra.js --manifest m.json --out DIR   (reuses playwright-core from NODE_PATH)
const fs = require('fs'), path = require('path');
const { chromium } = require('playwright-core');
const arg = k => { const i = process.argv.indexOf('--' + k); return i < 0 ? null : process.argv[i + 1]; };
const man = JSON.parse(fs.readFileSync(arg('manifest'), 'utf8')), OUT = arg('out'); fs.mkdirSync(OUT, { recursive: true });
function inPage() {
  const vis = el => { const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden') return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const sig = el => { const c = getComputedStyle(el); return [c.outlineStyle, c.outlineWidth, c.outlineColor, c.boxShadow, c.borderTopColor, c.backgroundColor, c.textDecorationLine].join('|'); };
  const q = s => [...document.querySelectorAll(s)];
  const name = el => { const lb = el.getAttribute('aria-labelledby'); if (lb && lb.split(/\s+/).some(i => (document.getElementById(i) || {}).textContent)) return 1;
    if ((el.getAttribute('aria-label') || '').trim() || (el.getAttribute('title') || '').trim()) return 1;
    if (el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]')) return 1; if (el.closest('label')) return 1; return 0; };
  const ctl = q('input,select,textarea').filter(e => !['hidden', 'submit', 'button', 'reset', 'image'].includes((e.type || '').toLowerCase()) && vis(e));
  const out = { unlabeled_controls: ctl.filter(e => !name(e)).length, controls: ctl.length };
  const focusables = q('a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex]:not([tabindex="-1"])').filter(vis).slice(0, 15);
  out.focusables = focusables.length; out.before = focusables.map(sig);
  const t = document.body.innerText || '';
  out.text = t.slice(0, 20000);
  out.counts = { table_rows: q('tr').length, inputs: q('input:not([type=hidden]),select,textarea').length, expandable: q('details').length + q('[aria-expanded]').filter(e => e.tagName !== 'NAV').length,
    h1: q('h1').length, links: q('a[href]').length, lang: document.documentElement.lang || '', title: document.title, scripts: q('script').length };
  return out;
}
(async () => {
  const br = await chromium.launch({ executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: ['--host-resolver-rules=MAP * ~NOTFOUND'] });
  const res = {};
  for (const a of man.artifacts) {
    const ctx = await br.newContext({ viewport: { width: 1280, height: 900 } }); const p = await ctx.newPage();
    await p.route(u => /^https?:/.test(u.toString()), r => r.abort());
    await p.goto('file://' + a.path, { waitUntil: 'load' }); await p.waitForTimeout(300);
    const r = await p.evaluate(inPage); const missing = [];
    await p.evaluate(() => { document.activeElement && document.activeElement.blur(); });
    for (let i = 0; i < r.focusables; i++) {
      await p.keyboard.press('Tab');
      const s = await p.evaluate(() => { const e = document.activeElement; if (!e || e === document.body) return null; const c = getComputedStyle(e);
        return { tag: e.tagName.toLowerCase(), sig: [c.outlineStyle, c.outlineWidth, c.outlineColor, c.boxShadow, c.borderTopColor, c.backgroundColor, c.textDecorationLine].join('|'), os: c.outlineStyle, ow: parseFloat(c.outlineWidth), oc: c.outlineColor, bs: c.boxShadow }; });
      if (!s) continue;
      const visibleOutline = s.os !== 'none' && s.ow > 0 && !/rgba\(\d+, \d+, \d+, 0\)/.test(s.oc);
      const changed = !r.before.includes(s.sig) || (s.bs && s.bs !== 'none');
      if (!(visibleOutline || changed)) missing.push(s.tag);
    }
    delete r.before; r.focus_missing = missing.length; r.focus_missing_tags = missing.slice(0, 10);
    res[a.id] = r; await ctx.close();
  }
  fs.writeFileSync(path.join(OUT, 'extra.json'), JSON.stringify(res, null, 1)); await br.close();
})().catch(e => { console.error(e); process.exit(1); });
