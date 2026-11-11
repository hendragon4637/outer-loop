from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280,320):
        pg=b.new_page(viewport={'width':w,'height':800}); pg.goto('file:///tmp/aq007x/run/A4_A1_r3/index.html')
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        if w!=390: continue
        names=lambda:pg.eval_on_selector_all('#body tr td:first-child','e=>e.map(x=>x.textContent)')
        pg.click('text=Sort by Age'); print(names(),pg.get_attribute('#th-age','aria-sort'))
        pg.click('text=Sort by Age'); print(names(),pg.get_attribute('#th-age','aria-sort'))
        pg.click('text=Sort by Name'); print(names(),pg.get_attribute('#th-age','aria-sort'),pg.get_attribute('#th-name','aria-sort'))
        pg.select_option('[aria-label="Role for Bo"]','Engineer'); print(pg.inner_text('#summary'))
        pg.click('text=Sort by Age')
        pg.fill('[aria-label="Age for Ana"]','10'); pg.press('[aria-label="Age for Ana"]','Tab'); print(pg.inner_text('#body'))
        pg.fill('[aria-label="Age for Ana"]','20'); pg.press('[aria-label="Age for Ana"]','Tab'); print(names())
        pg.fill('#new-name','bo'); pg.fill('#new-age','30'); pg.click('text=Add member'); print(pg.inner_text('#add-msg'))
        pg.fill('#new-name','Ed'); pg.click('text=Add member'); print(names(),pg.inner_text('#summary'))
        pg.fill('#new-age','30'); pg.click('text=Add member'); print(names(),pg.inner_text('#summary'))
        small=pg.evaluate('[...document.querySelectorAll("button,input,select")].filter(e=>{let r=e.getBoundingClientRect();return r.width<44||r.height<44}).length'); print('small',small)
    b.close()
