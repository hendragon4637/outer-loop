from playwright.sync_api import sync_playwright
SEL='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/B4_A2c1_r2/index.html')
        pg.check('#enabled'); pg.check('#email'); pg.check('#sms'); pg.check('#quiet')
        for e in pg.query_selector_all(SEL):
            if not e.is_visible(): continue
            r=e.bounding_box(); fs=e.evaluate('e=>getComputedStyle(e).fontSize')
            if r['width']<44 or r['height']<44: print(scheme,'SMALL',e.get_attribute('id'),r)
            if float(fs[:-2])<14: print('FONT',fs)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.click('#save'); print(pg.inner_text('#error'))
        pg.fill('#emailAddr','a@b.co'); pg.click('#save'); print(pg.inner_text('#error'))
        pg.fill('#phone','1234567'); pg.fill('#from','07:00'); pg.click('#save'); print(pg.inner_text('#error'))
        pg.fill('#from','08:00'); pg.click('#save'); print(pg.inner_text('#status'),pg.is_visible('#unsaved'))
        pg.fill('#phone','12345678'); print('unsaved',pg.is_visible('#unsaved'))
        pg.reload(); print('restored',pg.is_checked('#sms'),pg.input_value('#phone'))
        pg.uncheck('#enabled'); print('dis',pg.is_disabled('#email'),pg.is_visible('#emailAddr'))
        pg.check('#enabled'); print(pg.input_value('#emailAddr'))
        pg.click('#reset'); print('reset',pg.is_checked('#enabled'),pg.evaluate('localStorage.length'),pg.is_visible('#unsaved'),pg.input_value('#digest'))
        pg.screenshot(path=f'/tmp/aq007x/run/B4_A2c1_r2/shots/s_{scheme}.png')
    b.close()
