from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800});pg.goto('file:///tmp/aq007x/run/A4_A1_r2/index.html')
    names=lambda:pg.eval_on_selector_all('#tb td.n','e=>e.map(x=>x.textContent)')
    pg.click('#sa');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('#sa');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('#sn');print(names(),pg.get_attribute('#th-name','aria-sort'),pg.get_attribute('#th-age','aria-sort'))
    pg.select_option('[aria-label="Role for Bo"]','Manager');print(pg.inner_text('#summary'))
    pg.click('#sa');pg.click('#sa') if False else None
    pg.fill('[aria-label="Age for Ana"]','5');pg.dispatch_event('[aria-label="Age for Ana"]','change');print(pg.inner_text('#tb tr:first-child'),pg.input_value('[aria-label="Age for Ana"]'))
    pg.fill('[aria-label="Age for Ana"]','90');pg.dispatch_event('[aria-label="Age for Ana"]','change');print(names())
    pg.click('#f button');print(pg.inner_text('#fmsg'))
    pg.fill('#nn','ana');pg.fill('#na','30');pg.click('#f button');print(pg.inner_text('#fmsg'))
    pg.fill('#nn','Ed');pg.fill('#na','10');pg.click('#f button');print(pg.inner_text('#fmsg'))
    pg.fill('#na','20');pg.click('#f button');print(names(),pg.inner_text('#summary'))
    print(pg.evaluate('document.documentElement.scrollWidth'))
    for w in (320,1280):
        pg.set_viewport_size({'width':w,'height':800});print(w,pg.evaluate('document.documentElement.scrollWidth'))
    b.close()
