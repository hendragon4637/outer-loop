const { chromium } = require('/opt/npm-tools/node_modules/playwright');
const assert = require('assert');
(async () => {
  const b = await chromium.launch();
  const log = [];
  for (const w of [390, 768, 1440]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    const reqs = []; p.on('request', r => { if (!r.url().startsWith('file:')) reqs.push(r.url()); });
    await p.goto('file:///tmp/g7b/w3/out/index.html');
    const t = id => p.locator(`[data-testid="${id}"]`);
    const rows = () => t('results-table').locator('tr').count();
    assert.equal(await t('filter-region').inputValue(), 'All regions');
    assert.equal(await t('filter-period').inputValue(), 'Last 30 days');
    assert(!(await t('compare-toggle').isChecked()));
    assert.equal(await rows(), 3);
    assert(await t('comparison-label').isHidden());
    assert(await t('empty-state').isHidden());
    // East + 7 days -> empty, other filters unchanged
    await t('filter-region').selectOption('East');
    await t('filter-period').selectOption('Last 7 days');
    assert.equal(await rows(), 0);
    assert(await t('empty-state').isVisible());
    assert.equal(await t('filter-region').inputValue(), 'East');
    assert.equal(await t('filter-period').inputValue(), 'Last 7 days');
    assert.match(await t('status').innerText(), /No rows match East, Last 7 days/);
    // compare on
    await t('compare-toggle').check();
    assert(await t('comparison-label').isVisible());
    const lbl = await t('comparison-label').innerText();
    assert(/East, Last 7 days \(current\)/.test(lbl) && /East, the 7 days before that \(previous\)/.test(lbl));
    assert.equal(await t('filter-region').inputValue(), 'East');
    // changing region keeps period + compare
    await t('filter-region').selectOption('North');
    assert.equal(await t('filter-period').inputValue(), 'Last 7 days');
    assert(await t('compare-toggle').isChecked());
    assert.equal(await rows(), 1);
    assert.match(await t('applied-filters').innerText(), /North.*Last 7 days.*on/);
    // changing period keeps region + compare
    await t('filter-period').selectOption('This quarter');
    assert.equal(await t('filter-region').inputValue(), 'North');
    assert(await t('compare-toggle').isChecked());
    assert.match(await t('results-table').innerText(), /1400/);
    // compare off keeps region/period
    await t('compare-toggle').uncheck();
    assert(await t('comparison-label').isHidden());
    assert.equal(await t('filter-period').inputValue(), 'This quarter');
    // reset
    await t('reset-filters').click();
    assert.equal(await t('filter-region').inputValue(), 'All regions');
    assert.equal(await t('filter-period').inputValue(), 'Last 30 days');
    assert(!(await t('compare-toggle').isChecked()));
    assert.equal(await rows(), 3);
    assert.match(await t('status').innerText(), /reset to defaults/);
    await t('reset-filters').click();
    assert.match(await t('status').innerText(), /already at defaults/);
    // All regions + quarter = 3? no: 3 rows (N,S,E) 1400+990+760
    await t('filter-period').selectOption('This quarter');
    assert.equal(await rows(), 3);
    // no horizontal page scroll, no external requests
    const sw = await p.evaluate(() => document.documentElement.scrollWidth);
    assert(sw <= w, `h-scroll at ${w}: ${sw}`);
    assert.equal(reqs.length, 0);
    await p.screenshot({ path: `shot-${w}.png`, fullPage: true });
    log.push(`${w}px: all assertions passed, scrollWidth=${sw}`);
    await p.close();
  }
  await b.close();
  console.log(log.join('\n'));
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
