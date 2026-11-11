from playwright.sync_api import sync_playwright
import re
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A1_CAL2_r1/index.html')
    pg.click('#next')
    errs=[pg.inner_text('#e-name'),pg.inner_text('#e-address'),pg.inner_text('#e-postal')]
    print(errs, pg.evaluate('document.activeElement.id'))
    pg.fill('#name','Ann'); pg.fill('#address','1 Rd'); pg.fill('#postal',' 12345 ')
    pg.reload(); print('restored',pg.input_value('#name'))
    pg.click('#next'); print(pg.inner_text('#progress'),pg.evaluate('document.activeElement.id'))
    pg.reload(); print('step after reload',pg.inner_text('#progress'))
    pg.click('#place'); print(pg.inner_text('#e-method'))
    pg.check('#m-card'); pg.type('#card','4111111111111111'); print(pg.input_value('#card'))
    pg.fill('#card','12'); pg.click('#place'); print(pg.inner_text('#e-card'))
    pg.fill('#card',''); pg.type('#card','4111111111111111')
    pg.click('#place'); print(pg.inner_text('#status'), pg.is_visible('#retry'))
    pg.click('#retry'); print(pg.inner_text('#done'))
    pg.reload(); print('after reload',pg.is_visible('#step1'),repr(pg.input_value('#name')))
    print('hscroll',pg.evaluate('document.documentElement.scrollWidth>innerWidth'))
    b.close()
