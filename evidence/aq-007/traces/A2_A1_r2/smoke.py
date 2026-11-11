from playwright.sync_api import sync_playwright
U='file:///tmp/aq007x/run/A2_A1_r2/index.html'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (320,390,1280):
        pg=b.new_page(viewport={'width':w,'height':800}); pg.goto(U)
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        small=pg.evaluate('[...document.querySelectorAll("button,select,input:not([type=checkbox]),label:has(input)")].filter(e=>{let r=e.getBoundingClientRect();return r.height<44||r.width<44}).length')
        print(w,'small',small)
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto(U)
    names=lambda:pg.eval_on_selector_all('li .name','e=>e.map(x=>x.textContent)')
    print(names(),pg.inner_text('#count'),pg.inner_text('#summary'))
    pg.check('text=Music'); pg.check('text=Art'); pg.select_option('#city','Porto'); pg.fill('#search','n')
    print(names(),pg.inner_text('#count'),pg.inner_text('#summary'))
    pg.select_option('#sort','city'); pg.reload(); print('reload',names(),pg.inner_text('#summary'),pg.input_value('#sort'))
    pg.fill('#search','zzz'); print(pg.inner_text('#empty'),pg.inner_text('#count'))
    pg.fill('#search','jazz'); print(pg.inner_text('#count'))
    pg.click('#reset'); print(pg.evaluate('sessionStorage.length'),pg.inner_text('#summary'),pg.input_value('#sort'),pg.inner_text('#count'))
    b.close()
