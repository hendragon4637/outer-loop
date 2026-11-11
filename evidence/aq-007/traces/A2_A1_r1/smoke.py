from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A2_A1_r1/index.html')
    names=lambda:pg.eval_on_selector_all('#list .name','e=>e.map(x=>x.textContent)')
    print(names()); print(pg.inner_text('#count'),'|',pg.inner_text('#summary'))
    pg.check('input[value=Music]'); pg.check('input[value=Tech]'); pg.select_option('#city','Porto')
    print(names(),pg.inner_text('#count'),'|',pg.inner_text('#summary'))
    pg.fill('#q','ROCK'); print(names(),pg.inner_text('#count'),'|',pg.inner_text('#summary'))
    pg.select_option('#sort','Name Z-A'); pg.reload()
    print('restored',pg.input_value('#q'),pg.input_value('#city'),pg.input_value('#sort'),pg.is_checked('input[value=Music]'))
    pg.fill('#q','zzz'); print(pg.inner_text('#count'),pg.is_visible('#empty'))
    pg.fill('#q',''); pg.uncheck('input[value=Music]');pg.uncheck('input[value=Tech]');pg.select_option('#city','All cities')
    pg.select_option('#sort','City then name'); print(names())
    pg.click('#reset'); pg.reload(); print(names(),pg.input_value('#sort'),pg.inner_text('#summary'))
    for w in (320,390,1280):
        pg.set_viewport_size({'width':w,'height':800}); print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    b.close()
