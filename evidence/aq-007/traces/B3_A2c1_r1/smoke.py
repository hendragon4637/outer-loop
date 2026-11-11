from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/B3_A2c1_r1/index.html')
        pg.focus('[tabindex="0"]')
        for k in ['ArrowRight','ArrowRight','ArrowRight','ArrowRight','ArrowRight','Enter']:
            pg.keyboard.press(k)
        print(scheme,pg.evaluate("document.activeElement.getAttribute('aria-label')||document.activeElement.textContent.trim()"),pg.inner_text('#status'))
        for k in ['ArrowLeft','ArrowLeft','End','p']: pg.keyboard.press(k)
        print(pg.evaluate("document.activeElement.dataset.path"))
        pg.reload()
        print(pg.evaluate("[...document.querySelectorAll('[aria-expanded]')].map(e=>e.dataset.path+'='+e.getAttribute('aria-expanded'))"))
        print(pg.evaluate("[...document.querySelectorAll('[tabindex=\"0\"]')].length"))
        for e in pg.query_selector_all('[tabindex]'):
            if e.is_visible():
                r=e.bounding_box()
                if r['width']<44 or r['height']<44: print('SMALL',r)
        for w in (320,390):
            pg.set_viewport_size({'width':w,'height':844})
            print(w,pg.evaluate("document.documentElement.scrollWidth<=innerWidth"))
        pg.screenshot(path=f'/tmp/aq007x/run/B3_A2c1_r1/smoke_{scheme}.png')
    b.close()
