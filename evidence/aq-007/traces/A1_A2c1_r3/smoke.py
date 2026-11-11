from playwright.sync_api import sync_playwright
U='file:///tmp/aq007x/run/A1_A2c1_r3/index.html'
SEL='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
def audit(p,tag):
    for el in p.query_selector_all(SEL):
        if not el.is_visible(): continue
        r=el.bounding_box(); fs=el.evaluate('e=>getComputedStyle(e).fontSize')
        if r['width']<44 or r['height']<44 or float(fs[:-2])<14: print(tag,'SMALL',el.evaluate('e=>e.outerHTML.slice(0,60)'),r,fs)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        c=b.new_context(viewport={'width':390,'height':844},color_scheme=scheme); p=c.new_page(); p.goto(U)
        for w in (320,390,1280):
            p.set_viewport_size({'width':w,'height':844}); print(scheme,w,p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        p.set_viewport_size({'width':390,'height':844})
        audit(p,scheme+'s1')
        p.click('text=Next'); print(p.evaluate('document.activeElement.id'),p.inner_text('#e-name'),p.inner_text('#e-addr'),p.inner_text('#e-zip'))
        p.screenshot(path=f'shots/err_{scheme}.png')
        p.fill('#name','Ann');p.fill('#addr','1 Rd');p.fill('#zip',' 12345 ');p.click('text=Next')
        print(p.evaluate('document.activeElement.id'),p.inner_text('#progress'))
        p.reload(); print('reload',p.inner_text('#progress'),p.input_value('#name'))
        p.click('text=Place order'); print(p.inner_text('#e-method'))
        p.click('label:has-text("Card")'); audit(p,scheme+'s2')
        p.type('#card','4111111111111111'); print(p.input_value('#card'))
        p.fill('#card','12'); p.click('text=Place order'); print(p.inner_text('#e-card'))
        p.fill('#card','4111111111111111');p.click('text=Place order'); print(p.inner_text('#fail'))
        p.screenshot(path=f'shots/fail_{scheme}.png'); audit(p,scheme+'fail')
        p.click('text=Retry'); print(p.inner_text('#done'),p.evaluate('sessionStorage.length'))
        p.screenshot(path=f'shots/done_{scheme}.png')
        p.reload(); print(p.inner_text('#progress'),repr(p.input_value('#name')))
    b.close()
