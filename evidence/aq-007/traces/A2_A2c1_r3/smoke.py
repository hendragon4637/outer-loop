from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/A2_A2c1_r3/index.html')
        for e in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            r=e.bounding_box()
            fs=e.evaluate('e=>getComputedStyle(e).fontSize')
            if r['width']<44 or r['height']<44 or float(fs[:-2])<14: print(scheme,'BAD',r,fs)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.check('text=Music');pg.check('text=Art');pg.select_option('#city','Porto')
        print(pg.inner_text('#count'),'|',pg.inner_text('#summary'),'|',pg.inner_text('#list').replace('\n',' '))
        pg.select_option('#sort','City then name');pg.fill('#q','NIGHT')
        print(pg.inner_text('#count'),'|',pg.inner_text('#summary'))
        pg.reload();print('restored',pg.input_value('#q'),pg.input_value('#sort'),pg.is_checked('text=Music'))
        pg.screenshot(path=f'/tmp/aq007x/run/A2_A2c1_r3/shots/int_{scheme}.png')
        pg.fill('#q','zzz');print(pg.inner_text('#empty'),pg.inner_text('#count'))
        pg.click('#reset');print(pg.inner_text('#summary'),pg.inner_text('#count'),pg.evaluate('sessionStorage.length'))
        pg.select_option('#sort','Name Z-A');pg.check('text=Tech');pg.fill('#q','');print(pg.inner_text('#count'))
    b.close()
