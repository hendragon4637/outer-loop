from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
    for w in (390, 1280):
        pg = b.new_page(viewport={'width': w, 'height': 800})
        pg.goto('file:///tmp/aq007x/run/V3_A0_r2/index.html')
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
        tabs = pg.locator('[role=tab]')
        def state():
            return [(tabs.nth(i).get_attribute('aria-selected'), tabs.nth(i).get_attribute('tabindex')) for i in range(3)]
        def vis():
            return [pg.locator('[role=tabpanel]').nth(i).is_visible() for i in range(3)]
        def foc():
            return pg.evaluate('document.activeElement.textContent')
        assert vis() == [True, False, False]
        tabs.nth(0).focus()
        pg.keyboard.press('ArrowLeft'); assert foc() == 'Shipping' and vis() == [False, False, True], foc()
        pg.keyboard.press('ArrowRight'); assert foc() == 'Billing' and vis()[0]
        pg.keyboard.press('End'); assert foc() == 'Shipping' and vis()[2]
        pg.keyboard.press('Home'); assert foc() == 'Billing'
        pg.keyboard.press('ArrowRight'); assert foc() == 'Security' and state() == [('false','-1'),('true','0'),('false','-1')]
        tabs.nth(2).click(); assert vis() == [False, False, True]
        print(w, 'ok')
    b.close()
