from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800})
        pg.goto('file:///tmp/aq007x/run/V3_A0_r1/index.html')
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
        sel=lambda:pg.evaluate("[...document.querySelectorAll('[role=tab]')].map(t=>t.getAttribute('aria-selected')+t.tabIndex).join()")
        foc=lambda:pg.evaluate("document.activeElement.textContent")
        vis=lambda:pg.evaluate("[...document.querySelectorAll('[role=tabpanel]')].filter(e=>e.offsetParent).map(e=>e.textContent)")
        pg.click('#tab-security'); assert foc()=='Security' and vis()==['Security panel content'],vis()
        pg.keyboard.press('ArrowRight'); assert foc()=='Shipping'
        pg.keyboard.press('ArrowRight'); assert foc()=='Billing' and vis()==['Billing panel content']
        pg.keyboard.press('ArrowLeft'); assert foc()=='Shipping'
        pg.keyboard.press('Home'); assert foc()=='Billing'
        pg.keyboard.press('End'); assert foc()=='Shipping' and sel()=='false-1,false-1,true0',sel()
    print('ok')
