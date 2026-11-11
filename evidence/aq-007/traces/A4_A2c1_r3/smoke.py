from playwright.sync_api import sync_playwright
import re
SEL='a,button,input,select,textarea,summary,[role=button],[role=tab],[role=checkbox],[tabindex]'
def lum(c):
    r,g,b=[x/255 for x in c]
    f=lambda v: v/12.92 if v<=0.03928 else ((v+0.055)/1.055)**2.4
    return .2126*f(r)+.7152*f(g)+.0722*f(b)
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/A4_A2c1_r3/index.html')
        for e in pg.query_selector_all(SEL):
            if not e.is_visible(): continue
            bb=e.bounding_box()
            if bb['width']<44 or bb['height']<44: print(scheme,'SMALL',e.evaluate('e=>e.outerHTML.slice(0,60)'),bb)
            fs=e.evaluate('e=>parseFloat(getComputedStyle(e).fontSize)')
            if fs<14: print('FONT',fs)
        for w in (320,390,1280):
            pg.set_viewport_size({'width':w,'height':844})
            print(scheme,w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        pg.set_viewport_size({'width':390,'height':844})
        # contrast of main colors
        print(scheme,pg.evaluate('''()=>{const s=getComputedStyle(document.documentElement);return ['--text','--muted','--accent','--on-accent','--error','--card','--soft','--border'].map(k=>k+s.getPropertyValue(k))}'''))
    pg=b.new_page(viewport={'width':390,'height':844})
    pg.goto('file:///tmp/aq007x/run/A4_A2c1_r3/index.html')
    names=lambda:pg.eval_on_selector_all('tbody td.name','e=>e.map(x=>x.textContent)')
    print(names())
    pg.click('#b-age');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('#b-age');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('#b-name');print(names(),pg.get_attribute('#th-name','aria-sort'),pg.get_attribute('#th-age','aria-sort'))
    pg.click('#b-name');print(names())
    pg.select_option('[aria-label="Role for Bo"]','Manager');print(pg.inner_text('#summary'))
    pg.click('#b-age')
    pg.fill('[aria-label="Age for Di"]','20');pg.press('[aria-label="Age for Di"]','Tab');print(names())
    pg.fill('[aria-label="Age for Ana"]','5');pg.press('[aria-label="Age for Ana"]','Tab')
    print(pg.inner_text('tbody'),pg.input_value('[aria-label="Age for Ana"]'))
    pg.click('#b-name');pg.click('#b-name');print(pg.input_value('[aria-label="Age for Ana"]'))
    pg.click('button:text("Add member")');print(pg.inner_text('#e-name'),'|',pg.inner_text('#e-age'))
    pg.fill('#nn','ana');pg.fill('#na','30');pg.click('button:text("Add member")');print(pg.inner_text('#e-name'))
    pg.fill('#nn','Eve');pg.fill('#na','30');pg.click('button:text("Add member")');print(names(),pg.inner_text('#summary'))
    pg.screenshot(path='shots/after.png')
    b.close()
