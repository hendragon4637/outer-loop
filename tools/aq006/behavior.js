// AQ-006 behavior runner. Offline, deterministic. INTERNAL evidence.
// Usage: node behavior.js --manifest m.json --tasks tasks.json --map map.json --out out.json
// manifest {"artifacts":[{"id","path"}]}; map {id: task_id}; tasks.json {"tasks":[{"id","checks":[...]}]}
// Locators: {role,name} | {label} | {text} ; optional nth. Steps: click fill press select check tab wait.
// Asserts: visible hidden count(eq|min) focused attr text enabled disabled bodyHas bodyNot noHScroll.
const fs = require('fs'), crypto = require('crypto');
const { chromium } = require('playwright-core');
const arg = k => { const i = process.argv.indexOf('--' + k); return i < 0 ? null : process.argv[i + 1]; };
const man = JSON.parse(fs.readFileSync(arg('manifest'), 'utf8')), T = JSON.parse(fs.readFileSync(arg('tasks'), 'utf8')), MAP = JSON.parse(fs.readFileSync(arg('map'), 'utf8'));
const tasks = Object.fromEntries(T.tasks.map(t => [t.id, t])); const TO = 1500;
const re = s => new RegExp(s, 'i');
function loc(p, L) {
  let l;
  if (L.role) l = p.getByRole(L.role, L.name ? { name: re(L.name) } : {});
  else if (L.label) l = p.getByLabel(re(L.label));
  else if (L.text) l = p.getByText(re(L.text));
  else if (L.css) l = p.locator(L.css);
  else throw new Error('bad locator ' + JSON.stringify(L));
  return L.nth !== undefined ? l.nth(L.nth) : l.first();
}
const all = (p, L) => { let l; if (L.role) l = p.getByRole(L.role, L.name ? { name: re(L.name) } : {}); else if (L.label) l = p.getByLabel(re(L.label)); else if (L.css) l = p.locator(L.css); else l = p.getByText(re(L.text)); return l; };
async function step(p, s) {
  if (s.click) return loc(p, s.click).click({ timeout: TO });
  if (s.fill) return loc(p, s.fill).fill(String(s.value), { timeout: TO });
  if (s.select) return loc(p, s.select).selectOption(s.value, { timeout: TO });
  if (s.check) return loc(p, s.check).check({ timeout: TO });
  if (s.clickAt) return p.mouse.click(s.clickAt[0], s.clickAt[1]);
  if (s.press) return p.keyboard.press(s.press);
  if (s.tab) { for (let i = 0; i < s.tab; i++) await p.keyboard.press('Tab'); return; }
  if (s.wait) return p.waitForTimeout(s.wait);
  throw new Error('bad step ' + JSON.stringify(s));
}
async function assert(p, a) {
  if (a.visible) { await loc(p, a.visible).waitFor({ state: 'visible', timeout: TO }); return; }
  if (a.hidden) { const n = await all(p, a.hidden).evaluateAll(els => els.filter(e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; }).length); if (n) throw new Error('still visible ' + JSON.stringify(a.hidden)); return; }
  if (a.count) { const n = await all(p, a.count).count(); if (a.eq !== undefined && n !== a.eq) throw new Error(`count ${n} != ${a.eq}`); if (a.min !== undefined && n < a.min) throw new Error(`count ${n} < ${a.min}`); return; }
  if (a.focused) { const ok = await loc(p, a.focused).evaluate(el => el === document.activeElement, null, { timeout: TO }); if (!ok) throw new Error('not focused'); return; }
  if (a.attr) { const v = await loc(p, a.attr).getAttribute(a.name, { timeout: TO }); if (v === null || !re(a.value).test(v)) throw new Error(`attr ${a.name}=${v}`); return; }
  if (a.value) { const v = await loc(p, a.value).inputValue({ timeout: TO }); if (!re(a.is).test(v)) throw new Error('value=' + v); return; }
  if (a.order) { const t = await p.evaluate(() => document.body.innerText); let last = -1; for (const n of a.order) { const i = t.indexOf(n, last + 1); if (i < 0) throw new Error('missing/out of order: ' + n); last = i; } return; }
  if (a.inside) { const ok = await loc(p, a.inside).evaluate(el => el.contains(document.activeElement), null, { timeout: TO }); if (!ok) throw new Error('focus outside'); return; }
  if (a.text) { const t = await loc(p, a.text).innerText({ timeout: TO }); if (!re(a.has).test(t)) throw new Error('text lacks ' + a.has); return; }
  if (a.enabled) { if (!(await loc(p, a.enabled).isEnabled({ timeout: TO }))) throw new Error('disabled'); return; }
  if (a.disabled) { if (!(await loc(p, a.disabled).isDisabled({ timeout: TO }))) throw new Error('enabled'); return; }
  if (a.bodyHas) { const t = await p.evaluate(() => document.body.innerText); if (!re(a.bodyHas).test(t)) throw new Error('body lacks ' + a.bodyHas); return; }
  if (a.bodyNot) { const t = await p.evaluate(() => document.body.innerText); if (re(a.bodyNot).test(t)) throw new Error('body has ' + a.bodyNot); return; }
  if (a.noHScroll) { const o = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1); if (o) throw new Error('h-scroll'); return; }
  throw new Error('bad assert ' + JSON.stringify(a));
}
(async () => {
  const br = await chromium.launch({ executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: ['--host-resolver-rules=MAP * ~NOTFOUND'] });
  const res = {};
  for (const a of man.artifacts) {
    const t = tasks[MAP[a.id]]; const buf = fs.readFileSync(a.path);
    const r = { task: t.id, sha256: crypto.createHash('sha256').update(buf).digest('hex'), checks: {} };
    for (const c of t.checks) {
      const ctx = await br.newContext({ viewport: { width: c.vp || 1280, height: c.vp === 390 ? 800 : 900 } }); const p = await ctx.newPage();
      await p.route(u => /^https?:/.test(u.toString()), rt => rt.abort());
      p.on('dialog', d => d.dismiss());
      let ok = true, msg = '';
      try { await p.goto('file://' + a.path, { waitUntil: 'load' }); await p.waitForTimeout(200);
        for (const s of c.steps || []) await step(p, s);
        if (c.settle) await p.waitForTimeout(c.settle);
        for (const x of c.assert || []) await assert(p, x);
      } catch (e) { ok = false; msg = String(e.message).split('\n')[0].slice(0, 160); }
      r.checks[c.id] = { ok, dim: c.dim, msg }; await ctx.close();
    }
    res[a.id] = r;
  }
  fs.writeFileSync(arg('out'), JSON.stringify(res, null, 1)); await br.close();
})().catch(e => { console.error(e); process.exit(1); });
