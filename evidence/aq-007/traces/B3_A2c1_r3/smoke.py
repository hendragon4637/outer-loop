from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/B3_A2c1_r3/index.html')
        for e in pg.query_selector_all('a,button,input,[tabindex]'):
            if e.is_visible():
                r=e.bounding_box()
                if r['width']<44 or r['height']<44:print(scheme,'SMALL',r)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.focus('li[aria-label=Documents]')
        k=pg.keyboard
        def f():return pg.evaluate('document.activeElement.getAttribute("aria-label")')
        k.press('ArrowRight');k.press('ArrowRight');print(f())  # Reports
        k.press('ArrowRight');k.press('ArrowDown');k.press('Enter');print(f(),pg.inner_text('#status'))
        k.press('End');print(f());k.press('Home');print(f())
        k.press('p');print('type p',f());k.press('n');print('type n',f())
        k.press('Home');k.press('ArrowLeft');k.press('ArrowLeft');print(f())
        print(pg.evaluate('document.querySelectorAll("[tabindex=\'0\']").length'))
        pg.reload();print('after reload expanded',pg.evaluate('[...document.querySelectorAll("[aria-expanded=true]")].map(x=>x.getAttribute("aria-label"))'))
        pg.click('li[aria-label=Photos]>.row');print(pg.get_attribute('li[aria-label=Photos]','aria-expanded'))
        pg.screenshot(path=f'/tmp/aq007x/run/B3_A2c1_r3/s_{scheme}.png')
    b.close()
