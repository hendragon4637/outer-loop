from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/S3_A2c1_r1/index.html')
        for e in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            r=e.bounding_box()
            if r['width']<44 or r['height']<44: print('SMALL',r)
        txt=lambda:pg.inner_text('ul').replace('\n',' | ')
        print(scheme,pg.inner_text('#servings'),txt())
        pg.click('#dec');print(pg.inner_text('#servings'),txt())
        pg.click('#dec');pg.click('#dec');print(pg.inner_text('#servings'),txt(),pg.is_disabled('#dec'))
        pg.click('#inc');pg.focus('#inc');pg.keyboard.press('End');print(pg.inner_text('#servings'),pg.is_disabled('#inc'),pg.evaluate('document.activeElement.id'))
        pg.keyboard.press('Home');print(pg.inner_text('#servings'),pg.is_disabled('#dec'))
        pg.reload();print('reload',pg.inner_text('#servings'))
        pg.click('#reset');print(pg.inner_text('#servings'))
        pg.click('#dec');pg.click('#dec');print(txt())
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844});print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        pg.screenshot(path=f'inter_{scheme}.png')
    b.close()
