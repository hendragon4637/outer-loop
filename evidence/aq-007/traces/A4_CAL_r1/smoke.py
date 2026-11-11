from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800})
        pg.goto('file:///tmp/aq007x/run/A4_CAL_r1/index.html')
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
    names=lambda:pg.eval_on_selector_all('#rows tr td:first-child','e=>e.map(x=>x.textContent)')
    pg.click('#sort-age');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('#sort-age');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('#sort-name');print(names(),pg.get_attribute('#th-name','aria-sort'),pg.get_attribute('#th-age','aria-sort'))
    pg.select_option('[aria-label="Role for Bo"]','Engineer');print(pg.inner_text('#summary'))
    pg.click('#sort-age');pg.click('#sort-age')
    pg.fill('[aria-label="Age for Bo"]','50');pg.dispatch_event('[aria-label="Age for Bo"]','change');print(names())
    pg.fill('[aria-label="Age for Ana"]','5');pg.dispatch_event('[aria-label="Age for Ana"]','change')
    print(pg.inner_text('tbody'),pg.input_value('[aria-label="Age for Ana"]'))
    pg.click('#sort-age');print(names(),pg.input_value('[aria-label="Age for Ana"]'),'Age must be 18-99' in pg.inner_text('tbody'))
    pg.fill('[aria-label="Age for Ana"]','20');pg.dispatch_event('[aria-label="Age for Ana"]','change');print(names(),'Age must' in pg.inner_text('tbody'))
    b.close()
