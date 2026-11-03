// Own checks: keyboard-only primary task + independence/reset/undo at 3 widths. Run: node run.js (needs playwright + a chromium).
const { chromium } = require('playwright');
const url = 'file:///tmp/g7b/w2/out/index.html';
let fails = 0;
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) fails++; };
(async () => {
  const b = await chromium.launch();
  for (const w of [390, 768, 1440]) {
    console.log('--- width ' + w);
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    const reqs = []; p.on('request', r => { if (!r.url().startsWith('file:')) reqs.push(r.url()); });
    await p.goto(url);
    const t = id => p.getByTestId(id);
    const rows = () => p.locator('[data-testid=results-table] tbody tr').count();
    ok(await t('filter-region').inputValue() === 'All regions' && await t('filter-period').inputValue() === 'Last 30 days' && !(await t('compare-toggle').isChecked()), 'defaults');
    ok(await rows() === 3, 'default rows = 3');
    ok(await t('comparison-label').isHidden(), 'comparison label hidden when off');
    // keyboard only: focus region, choose East, period Last 7 days, compare on
    await p.keyboard.press('Tab'); ok(await p.evaluate(() => document.activeElement.id) === 'region', 'tab 1 -> region');
    await p.keyboard.type('East');
    ok(await t('filter-region').inputValue() === 'East', 'kbd region East');
    ok(await t('filter-period').inputValue() === 'Last 30 days', 'period unchanged after region change');
    ok(await rows() === 1, 'East/30d one row');
    await p.keyboard.press('Tab'); await p.keyboard.type('Last 7');
    ok(await t('filter-period').inputValue() === 'Last 7 days', 'kbd period Last 7 days');
    ok(await rows() === 0 && await t('empty-state').isVisible(), 'East/7d empty state shown, 0 rows');
    ok(/East/.test(await t('empty-state').innerText()) && /Last 30 days, This quarter/.test(await t('empty-state').innerText()), 'empty state explains + lists available periods');
    ok(/Region changed|Period changed/.test(await t('status').innerText()), 'status announced: ' + (await t('status').innerText()).slice(0, 60));
    await p.keyboard.press('Tab'); await p.keyboard.press('Space');
    ok(await t('compare-toggle').isChecked(), 'kbd compare on');
    const lab = await t('comparison-label').innerText();
    ok(await t('comparison-label').isVisible() && /East, Last 7 days \(current\) with East, the 7 days before that/.test(lab), 'comparison label: ' + lab);
    ok(await t('filter-region').inputValue() === 'East' && await t('filter-period').inputValue() === 'Last 7 days', 'compare toggle changed nothing else');
    ok(/East/.test(await t('applied-filters').innerText()) && /Last 7 days/.test(await t('applied-filters').innerText()) && /on/.test(await t('applied-filters').innerText()), 'applied filters text');
    // change region while compare on: label follows, compare stays on
    await p.getByTestId('filter-region').selectOption('North');
    ok(await t('compare-toggle').isChecked() && await t('filter-period').inputValue() === 'Last 7 days' && /North, Last 7 days \(current\)/.test(await t('comparison-label').innerText()), 'region change keeps period+compare, label updates');
    ok(await rows() === 1, 'North/7d one row');
    // reset via keyboard
    await t('reset-filters').focus(); await p.keyboard.press('Enter');
    ok(await t('filter-region').inputValue() === 'All regions' && await t('filter-period').inputValue() === 'Last 30 days' && !(await t('compare-toggle').isChecked()), 'reset restores defaults');
    const st = await t('status').innerText();
    ok(/Cleared: Region from North to All regions; Period from Last 7 days to Last 30 days; Compare from on to off/.test(st), 'reset reports exactly: ' + st);
    ok(await t('comparison-label').isHidden(), 'label hidden after reset');
    ok(await p.evaluate(() => document.activeElement.id) === 'reset', 'focus stays on reset');
    // undo
    ok(await t('undo-reset').isVisible(), 'undo offered');
    await t('undo-reset').focus(); await p.keyboard.press('Enter');
    ok(await t('filter-region').inputValue() === 'North' && await t('filter-period').inputValue() === 'Last 7 days' && await t('compare-toggle').isChecked(), 'undo restores previous');
    ok(await t('undo-reset').isHidden() && await p.evaluate(() => document.activeElement.id) === 'reset', 'undo hidden, focus to reset');
    // reset when already default
    await t('reset-filters').click(); await t('reset-filters').click();
    ok(/already at their defaults/.test(await t('status').innerText()) && await t('undo-reset').isHidden() === false, 'second reset: no-op message, earlier undo still offered');
    // empty-state action moves focus
    await t('filter-region').selectOption('East'); await t('filter-period').selectOption('Last 7 days');
    await p.getByRole('button', { name: 'Show East, This quarter' }).click();
    ok(await t('filter-period').inputValue() === 'This quarter' && await t('filter-region').inputValue() === 'East' && await rows() === 1 && await p.evaluate(() => document.activeElement.id) === 'period', 'empty-state action changes only period, focus to period');
    // layout
    ok(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal page scroll');
    ok(reqs.length === 0, 'no network requests');
    await p.screenshot({ path: `/tmp/g7b/w2/out/own-tests/shot-${w}.png`, fullPage: true });
    await p.close();
  }
  await b.close();
  console.log(fails ? fails + ' FAILED' : 'ALL PASSED');
  process.exit(fails ? 1 : 0);
})();
