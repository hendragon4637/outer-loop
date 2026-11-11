from playwright.sync_api import sync_playwright
U='file:///tmp/aq007x/run/B2_A2c1_r3/index.html'
SEL='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
def txt(p,i): return p.inner_text(i)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        ctx=b.new_context(viewport={'width':390,'height':844},color_scheme=scheme)
        p=ctx.new_page(); p.goto(U)
        for el in p.query_selector_all(SEL):
            if not el.is_visible(): continue
            r=el.bounding_box()
            if r['width']<44 or r['height']<44: print(scheme,'SMALL',el.evaluate('e=>e.outerHTML.slice(0,60)'),r)
            if float(el.evaluate('e=>getComputedStyle(e).fontSize')[:-2])<14: print('FONT',scheme)
        for w in (320,390,1280):
            p.set_viewport_size({'width':w,'height':844})
            print(scheme,w,p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        p.set_viewport_size({'width':390,'height':844})
        if scheme=='light':
            body=lambda: p.inner_text('main')
            print(body())
            p.fill('#promo','fiveoff'); p.click('#apply'); print(p.inner_text('#promoMsg')); print(p.inner_text('#summary'))
            p.fill('#promo','save10'); p.click('#apply'); print(p.inner_text('#summary'))
            p.check('#gift'); print(p.inner_text('#summary'))
            p.fill('#qty-bag','0'); p.dispatch_event('#qty-bag','change'); print(p.inner_text('li:nth-child(3)'))
            p.fill('#qty-bag','1.5'); p.dispatch_event('#qty-bag','change'); print(p.inner_text('li:nth-child(3)'))
            p.fill('#promo','fiveoff'); p.click('#apply'); print(p.inner_text('#promoMsg'))
            p.fill('#promo','FIVEOFF'); p.click('#apply'); print(p.inner_text('#promoMsg'))
            p.click('text=Remove Bag'); print(p.inner_text('#promoMsg')); print(p.inner_text('#summary'))
            p.reload(); print('reload',p.inner_text('#summary'), p.is_checked('#gift'))
            p.screenshot(path='shots/after.png')
            p.click('text=Remove Notebook'); p.click('text=Remove Pen'); print(p.inner_text('main'), p.is_visible('#controls'))
            p.reload(); print('reload empty',p.inner_text('main'))
            p.evaluate('localStorage.clear()')
            p.reload(); p.fill('#promo','FREESHIP'); p.click('#apply'); print(p.inner_text('#summary'))
            p.fill('#promo','x'); p.click('#apply'); print(p.inner_text('#promoMsg'))
        ctx.close()
    b.close()
