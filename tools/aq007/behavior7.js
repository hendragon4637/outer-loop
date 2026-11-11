// AQ-007 behavior runner (extends AQ-006 behavior.js: +reload,+uncheck,+dblclick steps; bodyHas/bodyNot poll up to 1.5s for async UI). Offline, deterministic. INTERNAL evidence.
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
// Label regexes are matched against the raw label text, which keeps source whitespace (e.g. '<input> Email'). Anchors must tolerate it.
// Regression: AQ-007 B4_A2c1_r2/B4_A2c2_r3 scored 5/24 and 6/24 because /^Email$/ never matched ' Email'; with this fix both score 24/24.
const lre = s => re(s.replace(/^\^/, '^\\s*').replace(/\$$/, '\\s*$'));
function loc(p, L) {
  let l;
  if (L.role) l = p.getByRole(L.role, L.name ? { name: re(L.name) } : {});
  else if (L.label) l = p.getByLabel(lre(L.label));
  else if (L.text) l = p.getByText(re(L.text));
  else if (L.css) l = p.locator(L.css);
  else throw new Error('bad locator ' + JSON.stringify(L));
  return L.nth !== undefined ? l.nth(L.nth) : l.first();
}
const all = (p, L) => { let l; if (L.role) l = p.getByRole(L.role, L.name ? { name: re(L.name) } : {}); else if (L.label) l = p.getByLabel(lre(L.label)); else if (L.css) l = p.locator(L.css); else l = p.getByText(re(L.text)); return l; };
async function step(p, s) {
  if (s.click) return loc(p, s.click).click({ timeout: TO });
  if (s.fill) return loc(p, s.fill).fill(String(s.value), { timeout: TO });
  if (s.select) return loc(p, s.select).selectOption(s.value, { timeout: TO });
  if (s.check) return loc(p, s.check).check({ timeout: TO });
  if (s.uncheck) return loc(p, s.uncheck).uncheck({ timeout: TO });
  if (s.dblclick) return loc(p, s.dblclick).dblclick({ timeout: TO });
  if (s.hash) { await p.evaluate(h => { location.hash = h; }, s.hash); return p.waitForTimeout(150); }
  if (s.reload) { await p.reload(); return p.waitForTimeout(150); }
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
  if (a.urlHas) { const u = p.url(); if (!re(a.urlHas).test(u)) throw new Error('url ' + u); return; }
  if (a.checked) { const v = await loc(p, a.checked).isChecked({ timeout: TO }); if (v !== (a.is !== false)) throw new Error('checked=' + v); return; }
  if (a.focused) { const ok = await loc(p, a.focused).evaluate(el => el === document.activeElement, null, { timeout: TO }); if (!ok) throw new Error('not focused'); return; }
  if (a.attr) { const v = await loc(p, a.attr).getAttribute(a.name, { timeout: TO }); if (v === null || !re(a.value).test(v)) throw new Error(`attr ${a.name}=${v}`); return; }
  if (a.value) { const v = await loc(p, a.value).inputValue({ timeout: TO }); if (!re(a.is).test(v)) throw new Error('value=' + v); return; }
  if (a.order) { const t = await p.evaluate(() => document.body.innerText); let last = -1; for (const n of a.order) { const i = t.indexOf(n, last + 1); if (i < 0) throw new Error('missing/out of order: ' + n); last = i; } return; }
  if (a.inside) { const ok = await loc(p, a.inside).evaluate(el => el.contains(document.activeElement), null, { timeout: TO }); if (!ok) throw new Error('focus outside'); return; }
  if (a.text) { const t = await loc(p, a.text).innerText({ timeout: TO }); if (!re(a.has).test(t)) throw new Error('text lacks ' + a.has); return; }
  if (a.enabled) { if (!(await loc(p, a.enabled).isEnabled({ timeout: TO }))) throw new Error('disabled'); return; }
  if (a.disabled) { if (!(await loc(p, a.disabled).isDisabled({ timeout: TO }))) throw new Error('enabled'); return; }
  if (a.bodyHas) { let t = ''; for (let i = 0; i < 8; i++) { t = await p.evaluate(() => document.body.innerText); if (re(a.bodyHas).test(t)) return; await p.waitForTimeout(200); } throw new Error('body lacks ' + a.bodyHas); }
  if (a.bodyNot) { let t = ''; for (let i = 0; i < 8; i++) { t = await p.evaluate(() => document.body.innerText); if (!re(a.bodyNot).test(t)) return; await p.waitForTimeout(200); } throw new Error('body has ' + a.bodyNot); }
  if (a.noHScroll) { const o = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1); if (o) throw new Error('h-scroll'); return; }
  throw new Error('bad assert ' + JSON.stringify(a));
}

// ---- cross-cutting checks (amendment 1): WCAG-derived, task-independent. enabled with --cross ----
const CROSS = process.argv.includes('--cross');
function pageClip() { const vis = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; };
  let n = 0; for (const e of document.querySelectorAll('body *')) { if (!vis(e)) continue; const c = getComputedStyle(e);
    const own = [...e.childNodes].some(x => x.nodeType === 3 && x.textContent.trim()); if (!own) continue;
    const hx = ['hidden', 'clip'].includes(c.overflowX) && e.scrollWidth > e.clientWidth + 1 && c.textOverflow !== 'ellipsis';
    const hy = ['hidden', 'clip'].includes(c.overflowY) && e.scrollHeight > e.clientHeight + 1; if (hx || hy) n++; }
  return { n, hscroll: document.documentElement.scrollWidth > window.innerWidth + 1 }; }
function darkInPage() { const P = s => { const m = /rgba?\(([^)]+)\)/.exec(s); if (!m) return null; const v = m[1].split(',').map(x => parseFloat(x)); return { r: v[0], g: v[1], b: v[2], a: v.length > 3 ? v[3] : 1 }; };
  const L = c => { const f = x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const bgOf = e => { for (let x = e; x; x = x.parentElement) { const c = P(getComputedStyle(x).backgroundColor); if (c && c.a > 0.9) return c; } return { r: 255, g: 255, b: 255, a: 1 }; };
  const rootL = L(bgOf(document.body)); let bad = 0, n = 0;
  for (const e of document.querySelectorAll('body *')) { const r = e.getBoundingClientRect(), cs = getComputedStyle(e); if (r.width <= 0 || r.height <= 0 || cs.visibility === 'hidden' || cs.display === 'none') continue;
    if (![...e.childNodes].some(x => x.nodeType === 3 && x.textContent.trim())) continue; const fg = P(cs.color), bg = bgOf(e); if (!fg) continue; n++;
    const l1 = L(fg), l2 = L(bg), cr = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05); const big = parseFloat(cs.fontSize) >= 24 || (parseFloat(cs.fontSize) >= 18.66 && +cs.fontWeight >= 700); if (cr < (big ? 3 : 4.5)) bad++; }
  return { rootL, bad, n }; }
function motionInPage() { let n = 0; const mx = s => Math.max(0, ...String(s).split(',').map(x => parseFloat(x) * (/ms/.test(x) ? 0.001 : 1) || 0));
  for (const e of document.querySelectorAll('*')) { const c = getComputedStyle(e); if (c.transitionProperty !== 'none' && mx(c.transitionDuration) > 0.01) n++; else if (c.animationName !== 'none' && mx(c.animationDuration) > 0.01) n++; else if (c.scrollBehavior === 'smooth') n++; }
  return n; }
function targetsInPage() { const vis = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; }; let n = 0, tags = [];
  for (const e of document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,[role=button],[role=tab],[role=switch],[role=checkbox]')) { if (!vis(e)) continue;
    if (e.tagName === 'A' && e.parentElement && [...e.parentElement.childNodes].some(x => x.nodeType === 3 && x.textContent.trim())) continue;
    let r = e.getBoundingClientRect(); if (['checkbox', 'radio'].includes(e.type)) { const l = e.closest('label') || (e.id && document.querySelector('label[for="' + CSS.escape(e.id) + '"]')); if (l) r = l.getBoundingClientRect(); }
    if (r.width < 43.5 || r.height < 43.5) { n++; tags.push(e.tagName.toLowerCase()); } } return { n, tags: tags.slice(0, 6) }; }
async function crossChecks(br, a) {
  const out = {}; const open = async (vp, opt = {}) => { const ctx = await br.newContext({ viewport: { width: vp, height: 800 }, ...opt }); const p = await ctx.newPage(); await p.route(u => /^https?:/.test(u.toString()), rt => rt.abort()); await p.goto('file://' + a.path, { waitUntil: 'load' }); await p.waitForTimeout(200); return [ctx, p]; };
  const run = async (id, f) => { let ok = true, msg = ''; try { const m = await f(); if (m) { ok = false; msg = m; } } catch (e) { ok = false; msg = String(e.message).split('\n')[0].slice(0, 160); } out[id] = { ok, dim: 'cross', msg }; };
  await run('x_reflow320', async () => { const [c, p] = await open(320); const r = await p.evaluate(pageClip); await c.close(); return r.hscroll ? 'h-scroll at 320px' : (r.n ? r.n + ' clipped' : ''); });
  await run('x_textspacing', async () => { const [c, p] = await open(390); await p.addStyleTag({ content: '*{line-height:1.5 !important;letter-spacing:.12em !important;word-spacing:.16em !important} p{margin-bottom:2em !important}' }); await p.waitForTimeout(100); const r = await p.evaluate(pageClip); await c.close(); return r.n ? r.n + ' clipped with text spacing' : ''; });
  await run('x_dark', async () => { const [c, p] = await open(1280, { colorScheme: 'dark' }); const r = await p.evaluate(darkInPage); await c.close(); return r.rootL > 0.35 ? 'page stays light in dark scheme' : (r.bad ? r.bad + ' low-contrast text nodes in dark scheme' : ''); });
  await run('x_motion', async () => { const [c, p] = await open(1280, { reducedMotion: 'reduce' }); const n = await p.evaluate(motionInPage); await c.close(); return n ? n + ' animated/transitioned element(s) with reduced motion' : ''; });
  await run('x_target44', async () => { const [c, p] = await open(390); const r = await p.evaluate(targetsInPage); await c.close(); return r.n ? r.n + ' target(s) under 44px ' + r.tags.join(',') : ''; });
  return out; }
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
    if (CROSS) Object.assign(r.checks, await crossChecks(br, a));
    res[a.id] = r;
  }
  fs.writeFileSync(arg('out'), JSON.stringify(res, null, 1)); await br.close();
})().catch(e => { console.error(e); process.exit(1); });
