from playwright.sync_api import sync_playwright
SEL='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
def txt(p):return p.inner_text('body')
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        c=b.new_context(viewport={'width':390,'height':844},color_scheme=scheme)
        p=c.new_page();p.goto('file:///tmp/aq007x/run/B2_A2c1_r2/index.html')
        for e in p.query_selector_all(SEL):
            if not e.is_visible():continue
            r=e.bounding_box()
            fs=e.evaluate('e=>getComputedStyle(e).fontSize')
            if r['width']<44 or r['height']<44 or float(fs[:-2])<14:print(scheme,'SMALL',e.evaluate('e=>e.outerHTML')[:60],r,fs)
        for w in (320,390,1280):
            p.set_viewport_size({'width':w,'height':844});print(scheme,w,p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        p.set_viewport_size({'width':390,'height':844})
        if scheme=='light':
            print(txt(p))
            p.fill('#promo','save10');p.click('#apply');print(txt(p))
            p.fill('#promo','fiveoff');p.click('#apply');print(p.inner_text('#pmsg'))
            p.fill('[aria-label],input >> nth=0','0') if False else None
            p.fill('label:has-text("Quantity for Bag") input','3');p.keyboard.press('Tab')
            p.fill('#promo','FIVEOFF');p.click('#apply');print(p.inner_text('#pmsg'),'|',p.inner_text('#sum'))
            p.check('#gift');print(p.inner_text('#sum'))
            p.fill('label:has-text("Quantity for Bag") input','2.5');p.keyboard.press('Tab');print(p.inner_text('li:has-text("Bag")'))
            p.fill('label:has-text("Quantity for Bag") input','1');p.keyboard.press('Tab');print(p.inner_text('#pmsg'))
            p.screenshot(path='shots/after.png')
            p.reload();print('RELOAD',p.inner_text('#sum'),p.is_checked('#gift'))
            for n in('Notebook','Pen','Bag'):p.click('text=Remove '+n)
            print(txt(p),p.is_visible('#sum'))
        c.close()
    b.close()
