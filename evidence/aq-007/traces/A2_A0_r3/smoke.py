from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800}); pg.goto('file:///tmp/aq007x/run/A2_A0_r3/index.html')
        print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    pg.check('text=Music'); pg.select_option('#city','Porto'); pg.fill('#search','ROCK')
    print(pg.inner_text('#count'),pg.inner_text('#summary'))
    pg.select_option('#sort','Name Z-A'); pg.reload()
    print(pg.inner_text('#summary'),pg.input_value('#sort'),pg.is_checked('input[value=Music]'))
    pg.fill('#search','zzz'); print(pg.inner_text('#empty'))
    pg.click('#reset'); print(pg.inner_text('#count'),pg.inner_text('#summary'),pg.evaluate('sessionStorage.length'))
    pg.select_option('#sort','City then name'); print(pg.eval_on_selector_all('li strong','e=>e.map(x=>x.textContent)'))
    pg.check('input[value=Art]'); pg.select_option('#city','Lisbon'); print(pg.inner_text('#count'))
    pg.check('input[value=Tech]'); pg.select_option('#city','Porto');pg.uncheck('input[value=Art]'); print(pg.inner_text('#count'))
