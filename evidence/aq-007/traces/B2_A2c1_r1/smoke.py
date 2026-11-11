from playwright.sync_api import sync_playwright
Q='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        errs=[];pg.on('pageerror',lambda e:errs.append(str(e)))
        pg.goto('file:///tmp/aq007x/run/B2_A2c1_r1/index.html')
        for e in pg.query_selector_all(Q):
            if not e.is_visible():continue
            r=e.bounding_box()
            if r['width']<44 or r['height']<44:print(scheme,'SMALL',e.evaluate('x=>x.outerHTML.slice(0,60)'),r)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        pg.set_viewport_size({'width':390,'height':844})
        t=lambda:pg.inner_text('#summary')
        print(scheme,t().replace('\n',' | '))
        pg.fill('#promo','save10');pg.click('#apply');print(pg.inner_text('#promomsg'),t().replace('\n',' | '))
        pg.fill('#promo','bogus');pg.click('#apply');print(pg.inner_text('#promomsg'))
        pg.check('#gift');print(t().replace('\n',' | '))
        pg.fill('[aria-label="Quantity for Pen"]','10');pg.dispatch_event('[aria-label="Quantity for Pen"]','change');print(pg.inner_text('#row-pen'))
        pg.click('#rmpromo');pg.fill('#promo','fiveoff');pg.click('#apply');print(pg.inner_text('#promomsg'))
        pg.click('text=Remove Bag');pg.click('text=Remove Notebook');print(pg.inner_text('#promomsg'),'|',t().replace('\n',' | '))
        pg.reload();print('reload',pg.inner_text('#items').replace('\n',' '),pg.is_checked('#gift'))
        pg.click('text=Remove Pen');print(pg.inner_text('main').replace('\n',' | '))
        pg.screenshot(path=f'/tmp/aq007x/run/B2_A2c1_r1/shots/i_{scheme}.png')
        print(errs)
    b.close()
