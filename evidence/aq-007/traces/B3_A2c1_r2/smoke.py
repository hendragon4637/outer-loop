from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/B3_A2c1_r2/index.html')
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844}); print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        for e in pg.query_selector_all('a,button,input,[tabindex]'):
            r=e.bounding_box()
            if r and (r['width']<44 or r['height']<44): print('SMALL',r)
        pg.keyboard.press('Tab'); print(pg.evaluate('document.activeElement.getAttribute("aria-label")'))
        pg.keyboard.press('ArrowRight');pg.keyboard.press('ArrowRight');pg.keyboard.press('ArrowRight');pg.keyboard.press('ArrowRight')
        print(pg.evaluate('document.activeElement.getAttribute("aria-label")'))
        pg.keyboard.press('Enter'); print(pg.inner_text('#status'))
        pg.keyboard.press('ArrowLeft');pg.keyboard.press('ArrowLeft');pg.keyboard.press('n'); print(pg.evaluate('document.activeElement.getAttribute("aria-label")'))
        pg.keyboard.press('End');pg.keyboard.press('d'); print(pg.evaluate('document.activeElement.getAttribute("aria-label")'))
        pg.reload(); print(pg.evaluate('[...document.querySelectorAll("[aria-expanded]")].map(e=>e.getAttribute("aria-expanded"))'), pg.evaluate('document.querySelectorAll("[tabindex=\\"0\\"]").length'))
        pg.screenshot(path=f'/tmp/aq007x/run/B3_A2c1_r2/m_{scheme}.png')
    b.close()
