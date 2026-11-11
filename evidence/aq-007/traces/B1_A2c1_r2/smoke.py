from playwright.sync_api import sync_playwright
U="file:///tmp/aq007x/run/B1_A2c1_r2/index.html"
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto(U)
        pg.fill('#q','silva');pg.press('#q','Enter')
        print(scheme,pg.inner_text('#status'),pg.inner_text('#results'))
        pg.wait_for_timeout(300);print('stale?',pg.inner_text('#results'))
        pg.fill('#q','ben');pg.click('text=Search >> nth=-1') if False else pg.press('#q','Enter')
        pg.wait_for_timeout(300);print(pg.inner_text('#count'),pg.inner_text('#results'))
        pg.wait_for_timeout(900);print('after silva timeout:',pg.inner_text('#results'))
        pg.fill('#q','  ');pg.press('#q','Enter');print(pg.inner_text('#status'))
        pg.fill('#q','ERROR');pg.press('#q','Enter');pg.wait_for_timeout(300)
        print(pg.inner_text('#status'),pg.is_visible('#retry'))
        pg.click('#retry');pg.wait_for_timeout(300);print(pg.inner_text('#status'))
        pg.fill('#q','Ana');pg.press('#q','Enter');pg.wait_for_timeout(300);print(pg.inner_text('#count'))
        pg.reload();print('recent',pg.inner_text('#recent'))
        pg.click('#recent button >> nth=1');pg.wait_for_timeout(300);print(pg.input_value('#q'))
        for el in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            if not el.is_visible():continue
            r=el.bounding_box()
            if r['width']<44 or r['height']<44:print('SMALL',el.inner_text(),r)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844});print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844});pg.screenshot(path=f'int_{scheme}.png')
    b.close()
