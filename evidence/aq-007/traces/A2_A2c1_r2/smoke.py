from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/A2_A2c1_r2/index.html')
        for e in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            r=e.bounding_box()
            if r and (r['width']<44 or r['height']<44): print(scheme,'small',r,e.evaluate('e=>e.outerHTML.slice(0,60)'))
        for w in (320,390):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.check('text=Tech'); pg.select_option('#city','Porto'); pg.fill('#q','c')
        print(pg.inner_text('#count'),'|',pg.inner_text('#summary'),'|',pg.inner_text('ul'))
        pg.reload(); print('restored',pg.inner_text('#summary'))
        pg.select_option('#sort','city'); pg.click('#reset'); pg.reload()
        print(pg.inner_text('#summary'),pg.input_value('#sort'),pg.inner_text('#count'))
        pg.select_option('#sort','za'); pg.reload(); print(pg.input_value('#sort'),pg.inner_text('ul').split('\n')[0])
        pg.fill('#q','zzz'); print(pg.inner_text('#empty'))
        pg.fill('#q','AI SUM'); print(pg.inner_text('#count'))
    b.close()
