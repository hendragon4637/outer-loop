from playwright.sync_api import sync_playwright
import sys
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/S1_A2c1_r1/index.html')
        for e in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            if not e.is_visible(): continue
            r=e.bounding_box(); fs=e.evaluate('e=>getComputedStyle(e).fontSize')
            if r['width']<44 or r['height']<44 or float(fs[:-2])<14: print('SMALL',scheme,e.evaluate('e=>e.outerHTML.slice(0,50)'),r,fs)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        def sub(): pg.click('text=Submit request'); return pg.inner_text('#error'), pg.evaluate('document.activeElement.id')
        print(sub())
        pg.fill('#start','2025-03-10'); print(sub())
        pg.fill('#end','2025-03-09'); print(sub())
        pg.fill('#end','2025-03-20'); print(pg.inner_text('#duration'),sub())
        pg.select_option('#type','Personal'); pg.fill('#end','2025-03-14'); print(sub())
        pg.select_option('#type','Sick'); pg.fill('#note','x'*101); print(pg.inner_text('#count'),sub())
        pg.fill('#note','hi'); pg.fill('#end','2025-03-10'); print(pg.inner_text('#duration'))
        pg.click('text=Submit request'); print(pg.inner_text('#result'))
        pg.screenshot(path=f'/tmp/aq007x/run/S1_A2c1_r1/ok_{scheme}.png')
        pg.click('text=New request'); print(pg.input_value('#start')=='' , pg.is_visible('#form'))
    b.close()
