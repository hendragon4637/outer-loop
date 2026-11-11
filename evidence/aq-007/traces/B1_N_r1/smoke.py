from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':1280,'height':800});pg.goto('file:///tmp/aq007x/run/B1_N_r1/index.html')
    pg.fill('#q','silva');pg.press('#q','Enter');print(pg.inner_text('#status'));pg.wait_for_timeout(900);print(pg.inner_text('#status'),pg.inner_text('#out'))
    pg.fill('#q','error');pg.click('#go');pg.wait_for_timeout(300);print(pg.inner_text('#status'))
    pg.click('text=Retry');pg.wait_for_timeout(300);print(pg.inner_text('#status'))
    pg.reload();print(pg.inner_text('#recent'))
    pg.set_viewport_size({'width':390,'height':800});print('scrollW',pg.evaluate('document.documentElement.scrollWidth'))
    b.close()
