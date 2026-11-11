from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto('file:///tmp/aq007x/run/B3_N_r1/index.html')
    pg.keyboard.press('Tab')
    foc=lambda: pg.evaluate("document.activeElement.getAttribute('aria-label')||document.activeElement.textContent.trim()")
    print(foc())
    for k in ['ArrowRight','ArrowRight','ArrowRight','ArrowDown','ArrowDown','ArrowLeft','End','Home','p','n','ArrowDown']: 
        pg.keyboard.press(k); print(k,foc())
    pg.keyboard.press('End'); pg.keyboard.press('Enter'); print(pg.inner_text('#sel'))
    pg.keyboard.press('Home'); pg.keyboard.press('ArrowRight'); pg.reload()
    print(pg.evaluate("[...document.querySelectorAll('[aria-expanded=true]')].map(e=>e.getAttribute('aria-label'))"))
    print(pg.evaluate("document.documentElement.scrollWidth"), pg.evaluate("document.querySelectorAll('[tabindex=\"0\"]').length"))
