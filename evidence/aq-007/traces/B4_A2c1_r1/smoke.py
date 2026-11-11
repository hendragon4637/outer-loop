from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/B4_A2c1_r1/index.html')
        pg.check('#enabled');pg.check('#email');pg.check('#sms');pg.check('#quiet')
        for el in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            if not el.is_visible(): continue
            r=el.bounding_box()
            if r['width']<44 or r['height']<44: print(scheme,'SMALL',el.get_attribute('id'),r)
            if el.evaluate('e=>parseFloat(getComputedStyle(e).fontSize)')<14: print('FONT',el.get_attribute('id'))
        pg.click('#save');print(scheme,pg.inner_text('#err'),pg.evaluate('document.activeElement.id'))
        pg.fill('#emailAddr','a@b.co');pg.click('#save');print(pg.inner_text('#err'),pg.evaluate('document.activeElement.id'))
        pg.fill('#phone','1234567');pg.fill('#from','07:00');pg.click('#save');print(pg.inner_text('#err'))
        pg.fill('#from','08:00');pg.click('#save');print(pg.inner_text('#status'),pg.is_visible('#unsaved'))
        pg.fill('#phone','12');print('unsaved',pg.is_visible('#unsaved'))
        pg.reload();print('restored',pg.input_value('#phone'),pg.is_checked('#email'))
        pg.uncheck('#enabled');print('digest dis',pg.is_disabled('#digest'),pg.is_visible('#emailWrap'))
        pg.check('#enabled');print(pg.input_value('#emailAddr'))
        pg.click('#reset');print('reset',pg.evaluate("localStorage.getItem('notificationSettings')"),pg.is_visible('#unsaved'))
        pg.screenshot(path=f'/tmp/aq007x/run/B4_A2c1_r1/s_{scheme}.png')
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':800});print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    b.close()
