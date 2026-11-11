from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/A4_A2c1_r2/index.html')
        for el in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'):
            if not el.is_visible(): continue
            r=el.bounding_box()
            if r['width']<44 or r['height']<44: print(scheme,'SMALL',el.evaluate('e=>e.outerHTML.slice(0,60)'),r)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.click('#b-age');print(pg.eval_on_selector_all('tbody tr td:first-child','e=>e.map(x=>x.textContent)'))
        pg.click('#b-age');print(pg.eval_on_selector_all('tbody tr td:first-child','e=>e.map(x=>x.textContent)'),pg.get_attribute('#th-age','aria-sort'))
        pg.select_option('[aria-label="Role for Bo"]','Manager');print(pg.inner_text('#summary'))
        pg.fill('[aria-label="Age for Ana"]','5');pg.press('[aria-label="Age for Ana"]','Tab');print(pg.inner_text('tbody'))
        pg.fill('[aria-label="Age for Ana"]','50');pg.press('[aria-label="Age for Ana"]','Tab');print(pg.eval_on_selector_all('tbody tr td:first-child','e=>e.map(x=>x.textContent)'))
        pg.fill('#nn','ana');pg.fill('#na','30');pg.click('text=Add member');print(pg.inner_text('#addmsg'))
        pg.fill('#nn','Ed');pg.click('text=Add member');print(pg.eval_on_selector_all('tbody tr td:first-child','e=>e.map(x=>x.textContent)'),pg.inner_text('#summary'))
        pg.screenshot(path=f'/tmp/aq007x/run/A4_A2c1_r2/m_{scheme}.png')
    b.close()
