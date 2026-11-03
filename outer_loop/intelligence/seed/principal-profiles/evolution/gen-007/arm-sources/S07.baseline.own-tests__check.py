import re, subprocess, time, sys, datetime
from playwright.sync_api import sync_playwright
srv = subprocess.Popen([sys.executable,'-m','http.server','8765','--bind','127.0.0.1','--directory','/tmp/g7b/w4/out'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
time.sleep(1)
R=[]
def ok(n,c): R.append((n,bool(c))); print(('PASS ' if c else 'FAIL ')+n)
try:
  with sync_playwright() as p:
    b=p.chromium.launch()
    reqs=[]
    for w in (390,768,1440):
      pg=b.new_page(viewport={'width':w,'height':900})
      pg.on('request',lambda r:reqs.append(r.url))
      pg.goto('http://127.0.0.1:8765/index.html')
      t=lambda i:pg.get_by_test_id(i)
      ok(f'{w}: no horizontal scroll', pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
      ok(f'{w}: summary hidden initially', not t('error-summary').is_visible() and not t('success').is_visible())
      t('submit').click()
      ok(f'{w}: summary visible + focused', t('error-summary').is_visible() and pg.evaluate("document.activeElement.dataset.testid")=='error-summary')
      ok(f'{w}: 4 summary links', t('error-summary').locator('a').count()==4)
      ok(f'{w}: 4 inline errors', all(t('error-'+k).count()==1 for k in ('fullname','dob','postcode','consent')))
      ok(f'{w}: status text', 'not been sent' in t('status').inner_text())
      ok(f'{w}: aria-invalid + describedby', t('field-dob').get_attribute('aria-invalid')=='true' and 'e-dob' in t('field-dob').get_attribute('aria-describedby'))
      t('error-summary').locator('a').nth(1).click()
      ok(f'{w}: link focuses dob', pg.evaluate("document.activeElement.dataset.testid")=='field-dob')
      # keep values
      t('field-fullname').fill('Ana Lopez'); t('field-dob').fill('31/02/2000'); t('field-postcode').fill('1234'); 
      t('submit').click()
      ok(f'{w}: values kept', t('field-fullname').input_value()=='Ana Lopez' and t('field-dob').input_value()=='31/02/2000')
      ok(f'{w}: fullname error gone, others stay', t('error-fullname').count()==0 and t('error-dob').count()==1 and t('error-postcode').count()==1 and t('error-consent').count()==1)
      ok(f'{w}: summary 3 items', t('error-summary').locator('li').count()==3)
      for v,exp in (('29/02/2001','exist'),('5/3/1990','DD/MM/YYYY'),('01/01/2999','past'),('abc','DD/MM/YYYY'),('',"Enter")):
        t('field-dob').fill(v); t('submit').click()
        ok(f'{w}: dob {v!r} -> {exp}', exp in t('error-dob').inner_text())
      today=datetime.date.today().strftime('%d/%m/%Y')
      t('field-dob').fill(today); t('submit').click()
      ok(f'{w}: dob today rejected', 'past' in t('error-dob').inner_text())
      for v in ('1234','123456','12 345','abcde'):
        t('field-postcode').fill(v); t('submit').click()
        ok(f'{w}: postcode {v!r} rejected', t('error-postcode').count()==1)
      t('field-dob').fill('29/02/2000'); t('field-postcode').fill('12345'); t('field-consent').check(); t('submit').click()
      ok(f'{w}: success shown', t('success').is_visible() and not t('error-summary').is_visible())
      ok(f'{w}: reference >=6 chars', re.search(r'[A-Za-z0-9-]{6,}',t('success').inner_text()) is not None and re.match(r'^CP-[A-Z0-9]{4}-[A-Z0-9]{4}$',t('reference').inner_text()))
      ok(f'{w}: status has ref', t('reference').inner_text() in t('status').inner_text())
      ok(f'{w}: no errors remain', pg.locator('[data-testid^=error-]:not([data-testid=error-summary])').count()==0)
      if w==390: pg.screenshot(path='/tmp/g7b/w4/out/own-tests/success-390.png')
      pg.close()
    # error screenshots
    for w in (390,1440):
      pg=b.new_page(viewport={'width':w,'height':900}); pg.goto('http://127.0.0.1:8765/index.html')
      pg.get_by_test_id('submit').click(); pg.screenshot(path=f'/tmp/g7b/w4/out/own-tests/errors-{w}.png',full_page=True); pg.close()
    ok('no external requests', all(u.startswith('http://127.0.0.1:8765') for u in reqs))
    b.close()
finally:
  srv.terminate()
print('TOTAL',sum(c for _,c in R),'/',len(R))
