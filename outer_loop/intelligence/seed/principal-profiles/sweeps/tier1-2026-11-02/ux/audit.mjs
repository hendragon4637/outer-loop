// Playwright + axe-core audit of the two prototypes. Run on the AI device: node audit.mjs <outdir>
import { chromium } from 'playwright';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const require = createRequire(import.meta.url);
const axeSource = readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const here = path.dirname(fileURLToPath(import.meta.url));
const out = process.argv[2] || path.join(here, 'evidence');
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const report = {};
for (const v of ['a', 'b']) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true });
  const page = await ctx.newPage();
  const consoleErrors = [];
  page.on('console', m => m.type() === 'error' && consoleErrors.push(m.text()));
  page.on('pageerror', e => consoleErrors.push(String(e)));
  await page.goto(pathToFileURL(path.join(here, `variant-${v}.html`)).href);
  const r = { steps: [] };
  const step = async (name, fn) => { try { await fn(); r.steps.push({ name, ok: true }); } catch (e) { r.steps.push({ name, ok: false, error: String(e).slice(0, 200) }); } };
  await page.screenshot({ path: path.join(out, `variant-${v}-initial.png`), fullPage: true });
  // task flow: error state first, then happy path
  if (v === 'a') {
    await step('submit empty shows amount error', async () => { await page.click('button[type=submit]'); if (!(await page.textContent('#amt-err')).includes('Enter an amount')) throw new Error('no error'); });
    await page.screenshot({ path: path.join(out, 'variant-a-error.png'), fullPage: true });
    await step('error moves focus to amount', async () => { if ((await page.evaluate(() => document.activeElement.id)) !== 'amt') throw new Error('focus not on amount'); });
    await step('save an expense (keyboard-reachable controls)', async () => {
      await page.fill('#amt', '12.50'); await page.click('label:has(input[value=Food]) span'); await page.click('button[type=submit]');
      if (!(await page.textContent('#status')).includes('Saved $12.50 under Food')) throw new Error('no success message');
      if ((await page.textContent('#total')) !== '$12.50') throw new Error('total wrong'); });
    await step('keyboard-only: tab order reaches every control', async () => {
      await page.reload(); const seen = new Set();
      for (let i = 0; i < 14; i++) { await page.keyboard.press('Tab'); seen.add(await page.evaluate(() => document.activeElement.id || document.activeElement.value || document.activeElement.tagName)); }
      for (const need of ['amt', 'date', 'note']) if (!seen.has(need)) throw new Error('not reached: ' + need); });
  } else {
    await step('save empty shows error', async () => { await page.click('#save'); if (!(await page.textContent('#msg')).includes('Enter an amount')) throw new Error('no error'); });
    await page.screenshot({ path: path.join(out, 'variant-b-error.png'), fullPage: true });
    await step('save an expense via keypad', async () => {
      for (const k of ['1', '2', '.', '5']) await page.click(`#pad button:text-is("${k}")`);
      await page.click('.cats button:text-is("Food")'); await page.click('#save');
      if (!(await page.textContent('#msg')).includes('Saved $12.50 under Food')) throw new Error('no success message');
      if ((await page.textContent('#total')) !== '$12.50') throw new Error('total wrong'); });
  }
  await page.screenshot({ path: path.join(out, `variant-${v}-after.png`), fullPage: true });
  await page.reload(); await page.addScriptTag({ content: axeSource });
  const axe = await page.evaluate(() => axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] }));
  r.axe = { violations: axe.violations.map(x => ({ id: x.id, impact: x.impact, nodes: x.nodes.length, help: x.help })), passes: axe.passes.length, incomplete: axe.incomplete.map(x => x.id) };
  r.touchTargetsBelow44px = await page.evaluate(() => [...document.querySelectorAll('button,input:not([type=radio]),label span,select')].map(e => { const b = e.getBoundingClientRect(); return { el: (e.id || e.textContent || e.tagName).trim().slice(0, 20), w: Math.round(b.width), h: Math.round(b.height) }; }).filter(t => t.h && t.h < 44));
  r.horizontalScroll = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  r.consoleErrors = consoleErrors;
  report[`variant-${v}`] = r;
  await ctx.close();
}
await browser.close();
writeFileSync(path.join(out, 'audit.json'), JSON.stringify(report, null, 2));
let bad = 0;
for (const [k, r] of Object.entries(report)) {
  const sc = r.axe.violations.filter(x => ['serious', 'critical'].includes(x.impact)).length;
  const stepsFailed = r.steps.filter(s => !s.ok).length;
  console.log(k, 'steps failed:', stepsFailed, '| axe violations:', r.axe.violations.length, '(serious/critical', sc + ')', '| small targets:', r.touchTargetsBelow44px.length, '| hscroll:', r.horizontalScroll, '| console errors:', r.consoleErrors.length);
  bad += sc + stepsFailed + r.consoleErrors.length;
}
process.exit(bad ? 1 : 0);
