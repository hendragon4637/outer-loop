from playwright.sync_api import sync_playwright
import pathlib
u=pathlib.Path('/tmp/aq007x/run/A2_CAL_r1/index.html').as_uri()
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto(u)
    cnt=lambda:pg.inner_text('#count')
    names=lambda:pg.eval_on_selector_all('#list li strong','e=>e.map(x=>x.textContent)')
    print(cnt(),names())
    print('hscroll',pg.evaluate('document.documentElement.scrollWidth>innerWidth'))
    pg.check('text=Music'); pg.check('text=Tech'); print(cnt(),names())
    pg.select_option('#city','Porto'); print(cnt(),names())
    pg.fill('#q','ROCK'); print(cnt(),names())
    pg.fill('#q','zzz'); print(cnt(),pg.is_visible('#empty'))
    pg.fill('#q','rock')
    pg.reload(); print('restored',pg.is_checked('text=Music'),pg.input_value('#city'),pg.input_value('#q'),cnt())
    pg.click('text=Reset filters'); print(cnt(),pg.evaluate('sessionStorage.length'))
    pg.reload(); print('after reset reload',cnt(),pg.input_value('#q'))
    b.close()
