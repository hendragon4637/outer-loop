from playwright.sync_api import sync_playwright
import sys
def lum(c):
    r=[x/255 for x in c]; r=[x/12.92 if x<=.03928 else ((x+.055)/1.055)**2.4 for x in r]
    return .2126*r[0]+.7152*r[1]+.0722*r[2]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ('light','dark'):
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/A3_A2c1_r2/index.html')
        def audit(tag):
            for e in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
                if not e.is_visible(): continue
                r=e.bounding_box()
                fs=e.evaluate('e=>getComputedStyle(e).fontSize')
                if r['width']<44 or r['height']<44 or float(fs[:-2])<14: print(scheme,tag,'SMALL',e.inner_text()[:20],r,fs)
        audit('init')
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        titles=lambda: pg.eval_on_selector_all('.title','e=>e.map(x=>x.textContent)')
        pg.click('text=Add note'); print(pg.inner_text('#add-err'))
        pg.fill('#new-note','x'*41); pg.click('text=Add note'); print(pg.inner_text('#add-err'))
        pg.fill('#new-note','  Water plants '); pg.click('text=Add note'); print(titles(), repr(pg.input_value('#new-note')))
        pg.click('button:text-is("Delete Call dentist")'); print(pg.inner_text('#undo-box'),titles())
        pg.keyboard.press('Control+z'); print(titles(),pg.inner_text('#undo-box')=='')
        pg.click('button:text-is("Edit Plan trip")'); print(pg.evaluate('document.activeElement.id'))
        pg.fill('#edit-3',' '); pg.keyboard.press('Enter'); print(pg.inner_text('li:nth-child(3) .err'))
        pg.fill('#edit-3','y'*41); pg.keyboard.press('Enter'); print(pg.inner_text('li:nth-child(3) .err'))
        audit('edit')
        pg.screenshot(path=f'edit_{scheme}.png')
        pg.fill('#edit-3','Plan big trip'); pg.keyboard.press('Enter'); print(pg.evaluate('document.activeElement.textContent'),pg.inner_text('#undo-box'))
        pg.click('#undo-btn'); print(titles())
        pg.click('button:text-is("Edit Plan trip")'); pg.keyboard.press('Escape'); print(pg.evaluate('document.activeElement.textContent'))
        pg.click('button:text-is("Edit Plan trip")'); pg.click('button:text-is("Delete Buy stamps")') if False else None
        pg.keyboard.press('Escape')
        pg.click('button:text-is("Edit Buy stamps")'); pg.fill('#edit-1','Z'); 
        # delete another while editing: other row delete
        pg.click('button:text-is("Delete Plan trip")'); print(titles(), pg.query_selector('#edit-1') is not None)
        audit('end')
        pg.screenshot(path=f'end_{scheme}.png')
    b.close()
