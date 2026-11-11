from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        c=b.new_context(viewport={'width':390,'height':844},color_scheme=scheme)
        pg=c.new_page();pg.goto('file:///tmp/aq007x/run/S2_A2c1_r1/index.html')
        pg.click('text=Vote');pg.wait_for_timeout(200);print(scheme,'msg:',pg.inner_text('#msg'))
        for el in pg.query_selector_all('a,button,input,select,textarea,[tabindex]'):
            if el.is_visible():
                r=el.bounding_box()
                if r['width']<44 or r['height']<44:print('SMALL',r)
        pg.focus('input[value="2"]');pg.keyboard.press('Space');pg.keyboard.press('Enter')
        print(pg.inner_text('#results'))
        pg.screenshot(path=f'shots/s_{scheme}.png')
        pg.reload();print('reload',pg.is_visible('#results'))
        pg.click('#change');print('checked Go',pg.is_checked('input[value="2"]'))
        pg.reload();print('after reload form',pg.is_visible('#form'),pg.is_visible('#results'))
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':800});print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        c.close()
    b.close()
