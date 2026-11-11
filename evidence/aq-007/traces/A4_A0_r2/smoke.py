from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800});pg.goto('file:///tmp/aq007x/run/A4_A0_r2/index.html')
    names=lambda:pg.eval_on_selector_all('#body tr td:first-child','e=>e.map(x=>x.textContent)')
    pg.click('text=Sort by Age');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('text=Sort by Age');print(names(),pg.get_attribute('#th-age','aria-sort'))
    pg.click('text=Sort by Name');print(names(),pg.get_attribute('#th-name','aria-sort'),pg.get_attribute('#th-age','aria-sort'))
    pg.select_option('[aria-label="Role for Bo"]','Manager');print(pg.inner_text('#summary'))
    pg.click('text=Sort by Age')
    pg.fill('[aria-label="Age for Ana"]','5');pg.press('[aria-label="Age for Ana"]','Tab');print(pg.inner_text('#body'),names())
    pg.fill('[aria-label="Age for Ana"]','99');pg.press('[aria-label="Age for Ana"]','Tab');print(names())
    pg.fill('#nn','bo');pg.fill('#na','30');pg.click('text=Add member');print(pg.inner_text('#addmsg'))
    pg.fill('#nn','');pg.click('text=Add member');print(pg.inner_text('#addmsg'))
    pg.fill('#nn','Ed');pg.fill('#na','10');pg.click('text=Add member');print(pg.inner_text('#addmsg'))
    pg.fill('#na','40');pg.click('text=Add member');print(names(),pg.inner_text('#summary'))
    for w in (390,1280):
        pg.set_viewport_size({'width':w,'height':800});print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    b.close()
