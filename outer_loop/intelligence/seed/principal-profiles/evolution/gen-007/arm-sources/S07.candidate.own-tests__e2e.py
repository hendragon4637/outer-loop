# Keyboard-only run of the primary task at 3 widths. Needs playwright + a Chromium. Serves ../ on localhost:8765.
import subprocess,sys,time,re
from playwright.sync_api import sync_playwright
srv=subprocess.Popen([sys.executable,'-m','http.server','8765','--bind','127.0.0.1','-d','..'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
time.sleep(1);fails=[]
def chk(c,m):
    print(('PASS ' if c else 'FAIL ')+m)
    if not c: fails.append(m)
def tid(p,i): return p.locator(f'[data-testid="{i}"]')
def focused(p): return p.evaluate("document.activeElement.getAttribute('data-testid')||document.activeElement.id||document.activeElement.tagName")
try:
  with sync_playwright() as pw:
    b=pw.chromium.launch()
    for w in (390,768,1440):
      print('--- width',w)
      pg=b.new_page(viewport={'width':w,'height':900});reqs=[]
      pg.on('request',lambda r:reqs.append(r.url))
      pg.goto('http://127.0.0.1:8765/index.html')
      chk(pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),f'{w}: no horizontal scroll')
      pg.keyboard.press('Tab');chk(focused(pg)=='field-fullname',f'{w}: first Tab -> full name')
      pg.keyboard.type('Ana Li')
      pg.keyboard.press('Tab')
      pg.keyboard.type('31/02/2000')   # dob unreal
      pg.keyboard.press('Tab');pg.keyboard.type('123')   # bad postcode
      pg.keyboard.press('Tab')           # consent left unchecked
      pg.keyboard.press('Tab');chk(focused(pg)=='submit',f'{w}: Tab reaches submit')
      pg.keyboard.press('Enter')
      chk(tid(pg,'error-summary').is_visible(),f'{w}: summary shown')
      chk(focused(pg)=='error-summary',f'{w}: focus moved to summary')
      chk(tid(pg,'error-summary').locator('li').count()==3,f'{w}: 3 items listed')
      chk(tid(pg,'error-fullname').count()==0,f'{w}: no name error')
      for k in ('dob','postcode','consent'): chk(tid(pg,'error-'+k).count()==1,f'{w}: error-{k} present')
      chk(tid(pg,'field-fullname').input_value()=='Ana Li' and tid(pg,'field-dob').input_value()=='31/02/2000' and tid(pg,'field-postcode').input_value()=='123',f'{w}: typed values kept')
      chk(tid(pg,'field-dob').get_attribute('aria-invalid')=='true' and 'error-dob' in tid(pg,'field-dob').get_attribute('aria-describedby'),f'{w}: dob aria-invalid + describedby')
      chk('3 problems' in tid(pg,'status').inner_text(),f'{w}: status announces 3 problems')
      pg.keyboard.press('Tab');pg.keyboard.press('Enter')   # first summary link
      chk(focused(pg)=='field-dob',f'{w}: summary link focuses dob')
      pg.keyboard.press('Control+a');pg.keyboard.type('15/06/1990')
      pg.keyboard.press('Tab');pg.keyboard.press('Control+a');pg.keyboard.type('12345')
      pg.keyboard.press('Tab');pg.keyboard.press('Space')
      chk(tid(pg,'field-consent').is_checked(),f'{w}: Space ticks consent')
      pg.keyboard.press('Tab');pg.keyboard.press('Enter')
      s=tid(pg,'success');chk(s.is_visible(),f'{w}: success shown')
      chk(re.search(r'[A-Za-z0-9-]{6,}',pg.locator('#ref').inner_text()) is not None,f'{w}: reference '+pg.locator('#ref').inner_text())
      chk(tid(pg,'error-summary').is_hidden(),f'{w}: summary hidden after success')
      chk(focused(pg)=='ok-h',f'{w}: focus on success heading')
      pg.keyboard.press('Tab');pg.keyboard.press('Enter')
      chk(focused(pg)=='field-fullname' and tid(pg,'field-fullname').input_value()=='' and 'cleared' in tid(pg,'status').inner_text(),f'{w}: new application clears + reports')
      chk(all(u.startswith('http://127.0.0.1') for u in reqs),f'{w}: only local requests')
      pg.screenshot(path=f'shot-{w}.png',full_page=True)
      pg.close()
    # empty submit, mouse-free
    pg=b.new_page(viewport={'width':390,'height':800});pg.goto('http://127.0.0.1:8765/index.html')
    tid(pg,'submit').focus();pg.keyboard.press('Enter')
    chk(tid(pg,'error-summary').locator('li').count()==4,'empty submit: 4 items')
    for v,exp in (('01/01/2999',True),('abc',True)):
      tid(pg,'field-dob').fill(v);tid(pg,'submit').click()
      chk(tid(pg,'error-dob').count()==1,f'dob {v!r} rejected')
    tid(pg,'field-fullname').fill('A');tid(pg,'field-dob').fill('01/01/1990');tid(pg,'field-postcode').fill('99999');tid(pg,'field-consent').check();tid(pg,'submit').click()
    chk(tid(pg,'success').is_visible(),'mouse resubmit after fixes succeeds without reload')
    b.close()
finally: srv.terminate()
print('FAILED:',fails if fails else 'none');sys.exit(1 if fails else 0)
