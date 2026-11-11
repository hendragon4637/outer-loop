from playwright.sync_api import sync_playwright
import time
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        ctx=b.new_context(viewport={'width':390,'height':844},color_scheme=scheme)
        pg=ctx.new_page(); pg.goto('file:///tmp/aq007x/run/B1_A2c1_r1/index.html')
        st=lambda: pg.inner_text('#status')
        assert st()=='Type a name to search'
        pg.click('button.primary'); assert st()=='Enter a name to search'
        pg.fill('#q','error'); pg.press('#q','Enter'); assert st()=='Searching'
        time.sleep(.4); assert st()=='Search failed. Please try again.'; assert pg.is_visible('#retry')
        pg.screenshot(path=f'shots/err_{scheme}.png')
        pg.click('#retry'); time.sleep(.4); assert st()=='No users found for "error"',st()
        pg.fill('#q','silva'); pg.click('button.primary'); pg.fill('#q','ben'); pg.click('button.primary')
        time.sleep(1); assert st()=='1 result' and pg.inner_text('#results')=='Ben Okoye',st()
        pg.fill('#q','SILVA'); pg.click('button.primary'); assert st()=='Searching' and not pg.is_visible('#results li')
        time.sleep(.9); assert st()=='2 results'
        pg.screenshot(path=f'shots/res_{scheme}.png')
        rec=[x.inner_text() for x in pg.query_selector_all('#recent button')]; print(scheme,rec)
        pg.reload(); assert [x.inner_text() for x in pg.query_selector_all('#recent button')]==rec
        pg.click('#recent button >> nth=2'); time.sleep(.3); print(pg.input_value('#q'),st())
        for el in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
            if not el.is_visible(): continue
            r=el.bounding_box()
            if r['width']<44 or r['height']<44: print('SMALL',r)
            if float(el.evaluate('e=>parseFloat(getComputedStyle(e).fontSize)'))<14: print('FONT')
        for w in (320,390):
            pg.set_viewport_size({'width':w,'height':844}); print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    b.close()
