from playwright.sync_api import sync_playwright
import time
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/B1_CAL2_r1/index.html')
    def go(t):
        pg.fill('#q',t);pg.press('#q','Enter')
    print(pg.inner_text('#out'))
    go('  ');print('blank:',pg.inner_text('#out'))
    go('silva');print('pending:',pg.inner_text('#out'));go('ben');time.sleep(1);print('overlap:',pg.inner_text('#out'))
    go('silva');time.sleep(.9);print(pg.inner_text('#out'))
    go('error');time.sleep(.4);print(pg.inner_text('#out'));pg.click('text=Retry');time.sleep(.4);print(pg.inner_text('#out'))
    go('error');time.sleep(.4);print('2nd:',pg.inner_text('#out'))
    go('zzz');time.sleep(.4);print(pg.inner_text('#out'))
    print('recent:',pg.inner_text('#recent'))
    pg.reload();print('after reload:',pg.inner_text('#recent').split('\n'))
    pg.click('#recent button >> nth=0');time.sleep(.4);print(pg.input_value('#q'),pg.inner_text('#out'))
    print('hscroll',pg.evaluate('document.documentElement.scrollWidth>innerWidth'))
    b.close()
