from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/A4_A2c1_r1/index.html')
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,'scroll ok',pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.fill('[aria-label="Age for Bo"]','5'); pg.dispatch_event('[aria-label="Age for Bo"]','change')
        pg.click('#add button')
        for e in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            if not e.is_visible(): continue
            r=e.bounding_box()
            if r['width']<44 or r['height']<44: print('SMALL',e.evaluate('e=>e.outerHTML.slice(0,60)'),r)
            if float(e.evaluate('e=>parseFloat(getComputedStyle(e).fontSize)'))<14: print('FONT')
        if scheme=='light':
            def rows(): return pg.eval_on_selector_all('#rows tr','t=>t.map(r=>r.cells[0].textContent)')
            pg.click('#sort-age'); print(rows(), pg.get_attribute('#th-age','aria-sort'))
            pg.click('#sort-age'); print(rows(), pg.get_attribute('#th-age','aria-sort'))
            pg.click('#sort-name'); print(rows(), pg.get_attribute('#th-name','aria-sort'), pg.get_attribute('#th-age','aria-sort'))
            pg.select_option('[aria-label="Role for Bo"]','Engineer'); print(pg.inner_text('#summary'))
            pg.click('#sort-age')
            pg.fill('[aria-label="Age for Ana"]','90'); pg.dispatch_event('[aria-label="Age for Ana"]','change'); print(rows())
            pg.fill('[aria-label="Age for Cy"]','7'); pg.dispatch_event('[aria-label="Age for Cy"]','change')
            print(pg.input_value('[aria-label="Age for Cy"]'),rows())
            for n,a in [('','30'),('ana','30'),('Ed','200'),('Ed','50')]:
                pg.fill('#new-name',n);pg.fill('#new-age',a);pg.click('#add button');print(n,a,'->',pg.inner_text('#formmsg'),rows())
            print(pg.inner_text('#summary'))
        pg.screenshot(path=f'/tmp/aq007x/run/A4_A2c1_r1/s390_{scheme}.png')
    b.close()
