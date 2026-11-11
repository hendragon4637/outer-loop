from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800})
        pg.goto('file:///tmp/aq007x/run/A4_A0_r1/index.html')
        names=lambda:pg.eval_on_selector_all('#body tr td:first-child','e=>e.map(x=>x.textContent)')
        print(w,'scroll',pg.evaluate('document.documentElement.scrollWidth'),names())
        pg.click('#b-name');pg.click('#b-name');print(names(),pg.get_attribute('#th-name','aria-sort'))
        pg.click('#b-age');print(names(),pg.get_attribute('#th-age','aria-sort'),pg.get_attribute('#th-name','aria-sort'))
        pg.select_option('[aria-label="Role for Bo"]','Manager');print(pg.inner_text('#summary'))
        pg.fill('[aria-label="Age for Cy"]','20');pg.dispatch_event('[aria-label="Age for Cy"]','change');print(names())
        pg.fill('[aria-label="Age for Cy"]','5');pg.dispatch_event('[aria-label="Age for Cy"]','change');print(pg.inner_text('#body'),names())
        pg.fill('#nn','ana');pg.fill('#na','30');pg.click('text=Add member');print(pg.inner_text('#formerr'))
        pg.fill('#nn','Ed');pg.fill('#na','22');pg.click('text=Add member');print(names(),pg.inner_text('#summary'))
        pg.fill('#nn','');pg.click('text=Add member');print(pg.inner_text('#formerr'))
    b.close()
