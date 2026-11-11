from playwright.sync_api import sync_playwright
import os
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A1_CAL_r1/index.html')
    pg.click('text=Next')
    errs=[t for t in pg.locator('.msg:visible').all_inner_texts()]
    print(errs, pg.evaluate('document.activeElement.id'))
    pg.fill('#name','Ann Lee');pg.fill('#addr','1 Main St');pg.fill('#zip','12345')
    pg.reload();print('after reload',pg.inner_text('#progress'),pg.input_value('#name'))
    pg.click('text=Next') if pg.inner_text('#progress')=='Step 1 of 2' else None
    pg.click('text=Place order');print(pg.inner_text('#pm-e'))
    pg.check('#pm-card');pg.fill('#card','1234');pg.click('text=Place order');print(pg.inner_text('#card-e'))
    pg.fill('#card','1234 5678 9012 3456');pg.click('text=Place order');print(pg.inner_text('#banner'))
    pg.click('#retry');print(pg.inner_text('#done'))
    print('hscroll',pg.evaluate('document.documentElement.scrollWidth>innerWidth'))
    pg.goto('file:///tmp/aq007x/run/A1_CAL_r1/index.html')
    print(pg.inner_text('#progress'))
    b.close()
