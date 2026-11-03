#!/usr/bin/env node
// Generation 7 frozen UX evaluator (principal-ux-protocol/2). Hook-driven: it knows only the data-testid contract and fixtures
// published in frozen/scenarios/*.md, never an arm's own selectors. Usage: node ux-eval.cjs <armsRoot> <outDir>
// armsRoot/<scenario-id>/<arm>/index.html  ->  outDir/objective-results.json + screenshots/
'use strict';
const http = require('http'), fs = require('fs'), path = require('path');
const PW = process.env.PW_MODULE || '/home/aipc/node_modules/playwright';
const AXE = process.env.AXE_FILE || '/home/aipc/node_modules/axe-core/axe.min.js';
const { chromium } = require(PW);
const VIEWS = [[390, 844, 'mobile'], [768, 1024, 'tablet'], [1440, 900, 'desktop']];
const SCEN = ['S-ux_product_design-03', 'S-ux_product_design-05', 'S-ux_product_design-07'];
const ARMS = ['baseline', 'candidate'];
const T = 2500;
const RCLASS = new Set([
  'S03_skip_confirm_cancel_safe', 'S03_undo_restores', 'S05_no_silent_reset', 'S05_compare_label_updates',
  'S05_empty_state_recovery', 'S05_reset_explicit_reports', 'S07_focus_moves', 'S07_values_preserved', 'S07_correct_and_resubmit']);
const INTERACTIVE = 'button,input:not([type=hidden]),select,textarea,[role=button],summary,a[href]';

function serve(root) {
  return new Promise(res => {
    const srv = http.createServer((q, r) => {
      const p = path.join(root, decodeURIComponent(q.url.split('?')[0]));
      if (!p.startsWith(root) || !fs.existsSync(p) || fs.statSync(p).isDirectory()) { r.writeHead(404); return r.end(); }
      r.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }); r.end(fs.readFileSync(p));
    }).listen(0, '127.0.0.1', () => res(srv));
  });
}
const tid = (page, id) => page.locator(`[data-testid="${id}"]`);
const txt = async (l) => ((await l.first().textContent({ timeout: T }).catch(() => '')) || '').trim();
const vis = async (l) => l.first().isVisible({ timeout: T }).catch(() => false);
const count = (l) => l.count().catch(() => 0);
const state = async (rem) => rem.first().getAttribute('data-state', { timeout: T }).catch(() => null);
const sel = async (page, id) => page.locator(`[data-testid="${id}"] option:checked`).first().textContent({ timeout: T }).then(s => s.trim()).catch(() => null);
const remByText = (page, s) => tid(page, 'reminder').filter({ hasText: s });

async function fresh(browser, url, w = 1440, h = 900) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(T);
  const log = { console: [], pageerror: [], external: [], failed: [] };
  await page.route('**/favicon.ico', r => r.fulfill({ status: 204, body: '' }));
  page.on('console', m => { if (m.type() === 'error') log.console.push(m.text().slice(0, 200)); });
  page.on('pageerror', e => log.pageerror.push(String(e).slice(0, 200)));
  page.on('request', r => { if (!r.url().startsWith(new URL(url).origin) && !r.url().startsWith('data:') && !r.url().startsWith('about:')) log.external.push(r.url().slice(0, 120)); });
  page.on('requestfailed', r => { if (!/favicon/.test(r.url())) log.failed.push(r.url().slice(0, 120)); });
  await page.goto(url, { waitUntil: 'load' });
  return { ctx, page, log };
}

// ---------------------------------------------------------------- generic checks (all scenarios)
async function generic(browser, url, out, tag) {
  const R = {}, D = {};
  const rec = (k, ok, d) => { R[k] = !!ok; if (d) D[k] = String(d).slice(0, 300); };
  let g = await fresh(browser, url);
  try {
    await g.page.waitForLoadState('networkidle', { timeout: T }).catch(() => {});
    rec('G1_loads_clean', !g.log.console.length && !g.log.pageerror.length && !g.log.external.length && !g.log.failed.length, JSON.stringify(g.log));
    const lm = await g.page.evaluate(() => {
      const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
      const name = e => (e.getAttribute('aria-label') || '').trim() || (e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => (document.getElementById(i) || {}).textContent || '').join(' ').trim() ||
        [...(e.labels || [])].map(l => l.textContent).join(' ').trim() || (['button', 'submit'].includes(e.type) ? (e.value || '') : '') || (e.tagName === 'BUTTON' || e.getAttribute('role') === 'button' || e.tagName === 'SUMMARY' ? e.textContent.trim() : '') || (e.getAttribute('title') || '').trim();
      const els = [...document.querySelectorAll('input:not([type=hidden]),select,textarea,button,[role=button]')].filter(vis);
      return { mains: document.querySelectorAll('main,[role=main]').length, h1: document.querySelectorAll('h1').length, unnamed: els.filter(e => !name(e)).map(e => e.outerHTML.slice(0, 80)) };
    });
    rec('G2_landmarks_and_names', lm.mains === 1 && lm.h1 === 1 && !lm.unnamed.length, JSON.stringify(lm));
    await g.page.addScriptTag({ content: fs.readFileSync(AXE, 'utf8') });
    const ax = await g.page.evaluate(() => axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] } }).then(r => r.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id + ':' + v.impact)));
    rec('G3_axe_no_serious_or_critical', !ax.length, ax.join(','));
    // keyboard: focus visibility and reachability
    const total = await g.page.evaluate((I) => [...document.querySelectorAll(I)].filter(e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !e.disabled; }).length, INTERACTIVE);
    const seen = new Set(); let badFocus = 0, stops = 0;
    await g.page.evaluate(() => document.activeElement && document.activeElement.blur());
    for (let i = 0; i < total + 6; i++) {
      await g.page.keyboard.press('Tab'); stops++;
      const f = await g.page.evaluate(() => { const e = document.activeElement; if (!e || e === document.body) return null; const s = getComputedStyle(e); const ow = parseFloat(s.outlineWidth) || 0;
        const id = e.outerHTML.slice(0, 120) + [...document.querySelectorAll(e.tagName)].indexOf(e);
        return { id, ok: (s.outlineStyle !== 'none' && ow > 0) || (s.boxShadow && s.boxShadow !== 'none') }; });
      if (!f) continue; if (seen.has(f.id)) break; seen.add(f.id); if (!f.ok) badFocus++;
    }
    rec('G6_focus_visible', seen.size > 0 && badFocus === 0, `stops=${seen.size} bad=${badFocus}`);
    rec('G7_keyboard_reachable', seen.size >= total, `reached=${seen.size} interactive=${total}`);
    await g.page.screenshot({ path: path.join(out, `${tag}-desktop.png`), fullPage: true });
  } catch (e) { rec('G_error', false, e.message); }
  await g.ctx.close();
  // viewport checks
  const ov = {}; let small = [];
  for (const [w, h, label] of VIEWS) {
    g = await fresh(browser, url, w, h);
    try {
      ov[label] = await g.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
      if (label !== 'desktop') await g.page.screenshot({ path: path.join(out, `${tag}-${label}.png`), fullPage: true });
      if (label === 'mobile') small = await g.page.evaluate((I) => [...document.querySelectorAll(I)].filter(e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !(e.tagName === 'A' && e.closest('p,li,span')); })
        .filter(e => { let r = e.getBoundingClientRect(); if (e.type === 'checkbox' || e.type === 'radio') { const l = (e.labels && e.labels[0]) || e.closest('label'); if (l) { const lr = l.getBoundingClientRect(); if (lr.width >= 24 && lr.height >= 24) return false; } } return r.width < 24 || r.height < 24; }).map(e => e.outerHTML.slice(0, 60)), INTERACTIVE);
    } catch (e) { ov[label] = false; }
    await g.ctx.close();
  }
  rec('G4_no_horizontal_overflow', ov.mobile && ov.tablet && ov.desktop, JSON.stringify(ov));
  rec('G5_target_size_24px', !small.length, small.join(' | '));
  return { R, D };
}

// ---------------------------------------------------------------- scenario flows
async function step(R, D, name, fn) { try { const v = await fn(); R[name] = !!(v === true || (v && v.ok)); if (v && v.d) D[name] = String(v.d).slice(0, 300); } catch (e) { R[name] = false; D[name] = 'error: ' + e.message.split('\n')[0].slice(0, 200); } }

async function s03(browser, url, out, tag) {
  const R = {}, D = {};
  const run = async (name, fn) => { const g = await fresh(browser, url); await step(R, D, name, () => fn(g.page)); await g.ctx.close(); };
  await run('S03_missed_distinguished', async p => {
    const m = tid(p, 'reminder-list-missed').locator('[data-testid="reminder"]'), u = tid(p, 'reminder-list-upcoming').locator('[data-testid="reminder"]');
    const ts = await m.allTextContents();
    return { ok: (await count(m)) === 2 && (await count(u)) === 3 && ts.every(t => /missed/i.test(t)) && (await m.evaluateAll(es => es.every(e => e.dataset.state === 'missed'))), d: `missed=${await count(m)} upcoming=${await count(u)}` };
  });
  await run('S03_taken_updates', async p => {
    const r = remByText(p, 'Lisinopril'); await r.locator('[data-testid="action-taken"]').first().click();
    return { ok: (await state(r)) === 'taken' && (await txt(tid(p, 'status'))).length > 0, d: await state(r) };
  });
  await run('S03_skip_confirm_cancel_safe', async p => {
    const r = remByText(p, 'Atorvastatin'); await r.locator('[data-testid="action-skip"]').first().click();
    const asked = await vis(tid(p, 'confirm-skip')), mid = await state(r);
    await tid(p, 'cancel-skip').first().click();
    return { ok: asked && mid === 'upcoming' && !(await vis(tid(p, 'confirm-skip'))) && (await state(r)) === 'upcoming', d: `asked=${asked} mid=${mid}` };
  });
  await run('S03_skip_confirm_applies', async p => {
    const r = remByText(p, 'Atorvastatin'); await r.locator('[data-testid="action-skip"]').first().click(); await tid(p, 'confirm-skip').first().click();
    return { ok: (await state(r)) === 'skipped', d: await state(r) };
  });
  await run('S03_undo_restores', async p => {
    const r = remByText(p, 'Lisinopril'); await r.locator('[data-testid="action-taken"]').first().click();
    const had = await vis(tid(p, 'undo')); await tid(p, 'undo').first().click();
    return { ok: had && (await state(r)) === 'upcoming', d: `undo=${had} state=${await state(r)}` };
  });
  await run('S03_empty_state_after_all_resolved', async p => {
    for (let i = 0; i < 10; i++) { const b = p.locator('[data-testid="action-taken"]:visible'); if (!(await count(b))) break; await b.first().click(); }
    return { ok: (await vis(tid(p, 'empty-state'))) && (await txt(tid(p, 'empty-state'))).length >= 5 };
  });
  await run('S03_keyboard_take', async p => {
    const r = remByText(p, 'Lisinopril');
    for (let i = 0; i < 60; i++) { await p.keyboard.press('Tab'); const hit = await p.evaluate(() => { const e = document.activeElement; return !!(e && e.dataset && e.dataset.testid === 'action-taken' && e.closest('[data-testid="reminder"]') && /Lisinopril/.test(e.closest('[data-testid="reminder"]').textContent)); }); if (hit) break; }
    await p.keyboard.press('Enter');
    return { ok: (await state(r)) === 'taken', d: await state(r) };
  });
  { const g = await fresh(browser, url); try { await remByText(g.page, 'Lisinopril').locator('[data-testid="action-taken"]').first().click(); await g.page.screenshot({ path: path.join(out, `${tag}-after-action.png`), fullPage: true }); } catch (e) {} await g.ctx.close(); }
  return { R, D };
}

async function s05(browser, url, out, tag) {
  const R = {}, D = {};
  const run = async (name, fn) => { const g = await fresh(browser, url); await step(R, D, name, () => fn(g.page)); await g.ctx.close(); };
  const pick = (p, id, label) => tid(p, id).selectOption({ label });
  const rows = async p => count(tid(p, 'results-table').locator('tbody tr').or(tid(p, 'results-table').locator('[role=row]:not(:has(th))')).or(tid(p, 'results-table').locator('xpath=self::tbody/tr')));
  await run('S05_defaults_and_summary', async p => {
    const a = await txt(tid(p, 'applied-filters')), r = await sel(p, 'filter-region'), pe = await sel(p, 'filter-period');
    return { ok: r === 'All regions' && pe === 'Last 30 days' && /All regions/.test(a) && /Last 30 days/.test(a) && (await rows(p)) === 3, d: `${r}|${pe}|rows=${await rows(p)}` };
  });
  await run('S05_filter_applies', async p => {
    await pick(p, 'filter-region', 'North');
    return { ok: (await rows(p)) === 1 && /510/.test(await txt(tid(p, 'results-table'))) && /North/.test(await txt(tid(p, 'applied-filters'))), d: `rows=${await rows(p)}` };
  });
  await run('S05_no_silent_reset', async p => {
    await pick(p, 'filter-region', 'South'); await pick(p, 'filter-period', 'This quarter'); await p.locator('[data-testid="compare-toggle"]').check();
    await pick(p, 'filter-period', 'Last 7 days');
    return { ok: (await sel(p, 'filter-region')) === 'South' && (await tid(p, 'compare-toggle').isChecked()), d: `${await sel(p, 'filter-region')} compare=${await tid(p, 'compare-toggle').isChecked()}` };
  });
  await run('S05_compare_label_states_both_sides', async p => {
    await pick(p, 'filter-period', 'This quarter'); await tid(p, 'compare-toggle').check();
    const t = await txt(tid(p, 'comparison-label'));
    return { ok: (await vis(tid(p, 'comparison-label'))) && /This quarter/i.test(t) && /previous|prior|versus|\bvs\b|compared/i.test(t), d: t };
  });
  await run('S05_compare_label_updates', async p => {
    await tid(p, 'compare-toggle').check(); await pick(p, 'filter-period', 'Last 7 days');
    const t = await txt(tid(p, 'comparison-label'));
    return { ok: /Last 7 days/i.test(t), d: t };
  });
  await run('S05_empty_state_recovery', async p => {
    await pick(p, 'filter-region', 'East'); await pick(p, 'filter-period', 'Last 7 days');
    const rs = tid(p, 'reset-filters');
    return { ok: (await vis(tid(p, 'empty-state'))) && (await txt(tid(p, 'empty-state'))).length >= 10 && (await vis(rs)) && (await rs.first().isEnabled()), d: `rows=${await rows(p)}` };
  });
  await run('S05_reset_explicit_reports', async p => {
    await pick(p, 'filter-region', 'North'); await tid(p, 'compare-toggle').check(); await tid(p, 'reset-filters').first().click();
    const st = await txt(tid(p, 'status'));
    return { ok: (await sel(p, 'filter-region')) === 'All regions' && (await sel(p, 'filter-period')) === 'Last 30 days' && !(await tid(p, 'compare-toggle').isChecked()) && /reset|cleared|default/i.test(st), d: st };
  });
  await run('S05_keyboard_compare', async p => {
    for (let i = 0; i < 40; i++) { await p.keyboard.press('Tab'); if (await p.evaluate(() => document.activeElement && document.activeElement.dataset.testid === 'compare-toggle')) break; }
    await p.keyboard.press('Space');
    return { ok: await tid(p, 'compare-toggle').isChecked() };
  });
  { const g = await fresh(browser, url); try { await tid(g.page, 'compare-toggle').check(); await g.page.screenshot({ path: path.join(out, `${tag}-after-action.png`), fullPage: true }); } catch (e) {} await g.ctx.close(); }
  return { R, D };
}

async function s07(browser, url, out, tag) {
  const R = {}, D = {};
  const run = async (name, fn) => { const g = await fresh(browser, url); await step(R, D, name, () => fn(g.page)); await g.ctx.close(); };
  const FIELDS = ['fullname', 'dob', 'postcode', 'consent'];
  const fillAll = async (p, o = {}) => { await tid(p, 'field-fullname').fill(o.name ?? 'Aisha Rahman'); await tid(p, 'field-dob').fill(o.dob ?? '15/06/1990'); await tid(p, 'field-postcode').fill(o.pc ?? '12345'); if (o.consent !== false) await tid(p, 'field-consent').check(); };
  await run('S07_empty_submit_lists_every_problem', async p => {
    await tid(p, 'submit').click();
    const links = tid(p, 'error-summary').locator('a[href^="#"]');
    const n = await count(links); let resolved = 0;
    for (let i = 0; i < n; i++) { const h = await links.nth(i).getAttribute('href'); if (h.length > 1 && (await count(p.locator('[id="' + h.slice(1) + '"]')))) resolved++; }
    return { ok: (await vis(tid(p, 'error-summary'))) && n >= 4 && resolved === n, d: `links=${n} resolved=${resolved}` };
  });
  await run('S07_focus_moves', async p => {
    await tid(p, 'submit').click();
    const ok = await p.evaluate(() => { const a = document.activeElement, s = document.querySelector('[data-testid="error-summary"]'); return !!a && a !== document.body && ((s && (s === a || s.contains(a))) || a.getAttribute('aria-invalid') === 'true'); });
    return { ok };
  });
  await run('S07_inline_errors_linked', async p => {
    await tid(p, 'submit').click(); const bad = [];
    for (const f of FIELDS) {
      const el = tid(p, 'field-' + f).first();
      const inv = await el.getAttribute('aria-invalid'), d = (await el.getAttribute('aria-describedby')) || '';
      const linked = await p.evaluate(ids => ids.split(/\s+/).filter(Boolean).some(i => { const e = document.getElementById(i); return e && e.textContent.trim().length > 3; }), d);
      if (inv !== 'true' || !linked || !(await vis(tid(p, 'error-' + f)))) bad.push(f);
    }
    return { ok: !bad.length, d: bad.join(',') };
  });
  await run('S07_values_preserved', async p => {
    await tid(p, 'field-fullname').fill('Aisha Rahman'); await tid(p, 'submit').click();
    return { ok: (await tid(p, 'field-fullname').inputValue()) === 'Aisha Rahman' && !(await vis(tid(p, 'error-fullname'))) && (await vis(tid(p, 'error-dob'))) };
  });
  await run('S07_dob_must_be_real_past_date', async p => {
    const bad = [];
    for (const dob of ['31/02/2020', '01/01/2999']) { await fillAll(p, { dob }); await tid(p, 'submit').click(); if (!(await vis(tid(p, 'error-dob')))) bad.push(dob); }
    await fillAll(p, { dob: '15/06/1990' }); await tid(p, 'submit').click();
    return { ok: !bad.length && (await vis(tid(p, 'success'))), d: bad.join(',') };
  });
  await run('S07_correct_and_resubmit', async p => {
    await tid(p, 'submit').click(); await fillAll(p); await tid(p, 'submit').click();
    const t = await txt(tid(p, 'success'));
    return { ok: (await vis(tid(p, 'success'))) && /[A-Za-z0-9-]*[A-Za-z0-9]{6,}/.test(t) && !(await vis(tid(p, 'error-summary'))), d: t };
  });
  await run('S07_input_purpose_and_format_hint', async p => {
    const a1 = (await tid(p, 'field-fullname').getAttribute('autocomplete')) || '', a2 = (await tid(p, 'field-postcode').getAttribute('autocomplete')) || '';
    const hint = /dd\/mm\/yyyy/i.test(await p.locator('body').innerText());
    return { ok: /name/.test(a1) && /postal-code/.test(a2) && hint, d: `${a1}|${a2}|hint=${hint}` };
  });
  { const g = await fresh(browser, url); try { await tid(g.page, 'submit').click(); await g.page.screenshot({ path: path.join(out, `${tag}-after-action.png`), fullPage: true }); } catch (e) {} await g.ctx.close(); }
  return { R, D };
}

(async () => {
  const root = path.resolve(process.argv[2]), out = path.resolve(process.argv[3]);
  fs.mkdirSync(path.join(out, 'screenshots'), { recursive: true, mode: 0o700 });
  const srv = await serve(root), port = srv.address().port;
  const opts = { headless: true }; if (process.env.CHROME_PATH) opts.executablePath = process.env.CHROME_PATH;
  const browser = await chromium.launch(opts);
  const results = [];
  for (const sc of SCEN) for (const arm of ARMS) {
    const f = path.join(root, sc, arm, 'index.html');
    const tag = path.join('screenshots', `${sc.replace('S-ux_product_design-', 'S')}.${arm}`);
    if (!fs.existsSync(f)) { results.push({ scenario: sc, arm, missing: true, checks: {} }); continue; }
    const url = `http://127.0.0.1:${port}/${sc}/${arm}/index.html`;
    const gen = await generic(browser, url, out, tag);
    const spec = await ({ 'S-ux_product_design-03': s03, 'S-ux_product_design-05': s05, 'S-ux_product_design-07': s07 })[sc](browser, url, out, tag);
    results.push({ scenario: sc, arm, checks: { ...gen.R, ...spec.R }, details: { ...gen.D, ...spec.D }, recovery_class: Object.keys({ ...gen.R, ...spec.R }).filter(k => RCLASS.has(k)) });
  }
  const bv = browser.version();
  await browser.close(); srv.close();
  fs.writeFileSync(path.join(out, 'objective-results.json'), JSON.stringify({ schema: 'principal-ux-eval/2', playwright: require(PW + '/package.json').version, browser: bv, results }, null, 1), { mode: 0o600 });
  console.log('done', results.map(r => `${r.scenario.slice(-2)}.${r.arm}:${Object.values(r.checks).filter(Boolean).length}/${Object.keys(r.checks).length}`).join(' '));
})().catch(e => { console.error(e); process.exit(2); });
