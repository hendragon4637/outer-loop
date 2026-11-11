from playwright.sync_api import sync_playwright
U='file:///tmp/aq007x/run/B1_A2c1_r3/index.html'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto(U)
        pg.fill('#q','silva'); pg.press('#q','Enter')
        pg.wait_for_timeout(100); print(scheme,'pending:',pg.inner_text('#status'),pg.locator('#results li').count())
        pg.fill('#q','ben'); pg.click('button[type=submit]')
        pg.wait_for_timeout(900); print('after overlap:',pg.inner_text('#count'),pg.locator('#results li').all_inner_texts())
        pg.fill('#q','  '); pg.press('#q','Enter'); print(pg.inner_text('#status'))
        pg.fill('#q','zzz'); pg.press('#q','Enter'); pg.wait_for_timeout(300); print(pg.inner_text('#status'))
        pg.fill('#q','ERROR'); pg.press('#q','Enter'); pg.wait_for_timeout(300); print(pg.inner_text('#error'))
        pg.click('#retry'); pg.wait_for_timeout(300); print(pg.inner_text('#status'))
        pg.fill('#q','a'); pg.press('#q','Enter'); pg.wait_for_timeout(300)
        print('recent',pg.locator('#recent button').all_inner_texts())
        pg.reload(); print('after reload',pg.locator('#recent button').all_inner_texts())
        pg.click('#recent button >> nth=0'); pg.wait_for_timeout(300); print(pg.input_value('#q'),pg.inner_text('#count'))
        pg.screenshot(path=f'shots/smoke_{scheme}.png')
        for el in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            if not el.is_visible(): continue
            r=el.bounding_box(); fs=el.evaluate('e=>getComputedStyle(e).fontSize')
            if r['width']<44 or r['height']<44 or float(fs[:-2])<14: print('BAD',el.evaluate('e=>e.outerHTML.slice(0,60)'),r,fs)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':800}); print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    b.close()
