from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800})
        pg.goto('file:///tmp/aq007x/run/A4_A0_r3/index.html')
        names=lambda:pg.eval_on_selector_all('#rows tr','r=>r.map(x=>x.querySelector("th").textContent)')
        print(w,'scroll',pg.evaluate('document.documentElement.scrollWidth>innerWidth'))
        pg.click('text=Sort by Age');print(names(),pg.get_attribute('#th-age','aria-sort'))
        pg.click('text=Sort by Age');print(names(),pg.get_attribute('#th-age','aria-sort'))
        pg.click('text=Sort by Name');print(names(),pg.get_attribute('#th-name','aria-sort'),pg.get_attribute('#th-age','aria-sort'))
        pg.select_option('[aria-label="Role for Bo"]','Manager');print(pg.inner_text('#summary'))
        pg.fill('[aria-label="Age for Ana"]','5');pg.press('[aria-label="Age for Ana"]','Tab')
        print(pg.inner_text('tbody tr:first-child'))
        pg.fill('[aria-label="Age for Ana"]','50');pg.press('[aria-label="Age for Ana"]','Tab');print(pg.inner_text('tbody tr:first-child'))
        pg.click('text=Sort by Age');pg.fill('[aria-label="Age for Ana"]','20');pg.press('[aria-label="Age for Ana"]','Tab');print(names())
        for n,a in (('','30'),('ana','30'),('Ed','10'),('Ed','22')):
            pg.fill('#new-name',n);pg.fill('#new-age',a);pg.click('text=Add member');print(repr(pg.inner_text('#formerr')),names())
        print(pg.inner_text('#summary'))
    b.close()
