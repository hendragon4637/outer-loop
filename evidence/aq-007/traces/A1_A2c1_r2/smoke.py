from playwright.sync_api import sync_playwright
import sys
f='file:///tmp/aq007x/run/A1_A2c1_r2/index.html'
SEL='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        c=b.new_context(viewport={'width':390,'height':844},color_scheme=scheme)
        pg=c.new_page();pg.goto(f)
        def audit(tag):
            for e in pg.query_selector_all(SEL):
                if not e.is_visible():continue
                r=e.bounding_box()
                if r['width']<44 or r['height']<44:print(scheme,tag,'SMALL',e.evaluate('e=>e.outerHTML.slice(0,60)'),r)
                if float(e.evaluate('e=>getComputedStyle(e).fontSize')[:-2])<14:print('FONT',tag)
        audit('s1')
        pg.click('text=Next')
        print(scheme,'errs',[t for t in pg.locator('.err').all_inner_texts() if t],pg.evaluate('document.activeElement.id'))
        pg.fill('#name','Ann Lee');pg.fill('#addr','1 Main St');pg.fill('#zip',' 12345 ')
        pg.reload();print('restored',pg.input_value('#name'))
        pg.click('text=Next');print(pg.inner_text('#progress'),pg.evaluate('document.activeElement.textContent'))
        pg.click('text=Card');audit('s2')
        pg.click('text=Place order');print(pg.inner_text('#e-card'))
        pg.fill('#card','4111111111111111');print(pg.input_value('#card'))
        pg.click('text=Place order');print(pg.inner_text('#fail'))
        pg.screenshot(path=f'/tmp/aq007x/run/A1_A2c1_r2/s2_{scheme}.png')
        pg.click('#retry');print(pg.inner_text('#done'))
        pg.reload();print('after',pg.input_value('#name')=='' ,pg.inner_text('#progress'))
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':800});print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        c.close()
