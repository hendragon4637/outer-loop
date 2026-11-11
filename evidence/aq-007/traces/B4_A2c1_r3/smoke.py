from playwright.sync_api import sync_playwright
Q='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/B4_A2c1_r3/index.html')
        pg.check('#enabled');pg.check('#email');pg.check('#sms');pg.check('#quiet')
        for e in pg.query_selector_all(Q):
            if not e.is_visible(): continue
            r=e.bounding_box(); fs=e.evaluate('e=>getComputedStyle(e).fontSize')
            if r['width']<44 or r['height']<44 or float(fs[:-2])<14: print(scheme,'SMALL',e.evaluate('e=>e.id'),r,fs)
        for w in (320,390):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.screenshot(path=f'/tmp/aq007x/run/B4_A2c1_r3/inter_{scheme}.png',full_page=True)
    pg=b.new_page(viewport={'width':390,'height':844})
    pg.goto('file:///tmp/aq007x/run/B4_A2c1_r3/index.html')
    d=lambda i:pg.is_disabled('#'+i)
    print('off disabled',[d(i) for i in ['email','sms','push','quiet','digest','from','to']])
    pg.check('#enabled');print('digest dis',d('digest'),'from dis',d('from'))
    pg.check('#email');print('digest dis',d('digest'),pg.is_visible('#emailAddr'))
    pg.click('#save');print(pg.inner_text('#error'),pg.evaluate('document.activeElement.id'))
    pg.fill('#emailAddr','a@b.co');pg.check('#sms');pg.click('#save');print(pg.inner_text('#error'))
    pg.fill('#phone','555-1234567');pg.check('#quiet');pg.fill('#from','07:00');pg.click('#save');print(pg.inner_text('#error'))
    pg.fill('#from','08:00');pg.click('#save');print(pg.inner_text('#status'),pg.is_visible('#unsaved'))
    pg.reload();print('restored',pg.is_checked('#sms'),pg.input_value('#phone'),pg.is_visible('#unsaved'))
    pg.uncheck('#enabled');print('unsaved',pg.is_visible('#unsaved'));pg.check('#enabled');print(pg.input_value('#emailAddr'),pg.is_visible('#unsaved'))
    pg.click('#reset');print(pg.evaluate('localStorage.getItem("notificationSettings")'),pg.is_checked('#enabled'),pg.input_value('#digest'),pg.is_visible('#unsaved'))
    b.close()
