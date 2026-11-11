from playwright.sync_api import sync_playwright
import re
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A2_CAL2_r1/index.html')
    names=lambda:pg.eval_on_selector_all('#list li strong','e=>e.map(x=>x.textContent)')
    assert pg.inner_text('#count')=='8 events'
    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    pg.check('text=Music'); pg.check('text=Tech')
    pg.select_option('#city','Porto'); pg.fill('#q','ROCK')
    print(names(),pg.inner_text('#count'),pg.inner_text('#summary'))
    assert names()==['Rock Fest'] and pg.inner_text('#count')=='1 event'
    assert pg.inner_text('#summary')=='Filters: Music, Tech, Porto, search: ROCK'
    pg.select_option('#sort','City then name')
    pg.reload()
    assert pg.input_value('#q')=='ROCK' and pg.input_value('#city')=='Porto' and pg.input_value('#sort')=='City then name'
    assert pg.is_checked('input[value=Music]')
    pg.fill('#q','zzz'); assert pg.is_visible('#empty') and pg.inner_text('#count')=='0 events'
    pg.click('#reset'); pg.reload()
    assert pg.inner_text('#summary')=='Filters: none' and pg.input_value('#sort')=='Name A-Z' and pg.inner_text('#count')=='8 events'
    pg.select_option('#sort','City then name'); print(names())
    pg.select_option('#sort','Name Z-A'); print(names())
    print('OK')
