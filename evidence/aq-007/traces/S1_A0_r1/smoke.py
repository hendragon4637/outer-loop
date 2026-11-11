from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
    for w in (390, 1280):
        pg = b.new_page(viewport={'width': w, 'height': 800})
        pg.goto('file:///tmp/aq007x/run/S1_A0_r1/index.html')
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'), w
        def sub():
            pg.click('text=Submit request')
            return pg.inner_text('#error'), pg.evaluate('document.activeElement.id')
        print(sub())
        pg.fill('#start', '2025-03-01'); print(sub())
        pg.fill('#end', '2025-02-01'); print(sub())
        pg.fill('#end', '2025-03-11'); print(pg.inner_text('#duration'), sub())
        pg.fill('#end', '2025-03-01'); print(pg.inner_text('#duration'))
        pg.select_option('#type', 'Personal'); pg.fill('#end', '2025-03-04'); print(sub())
        pg.fill('#end', '2025-03-03'); pg.fill('#note', 'x'*101); print(pg.inner_text('#count'), sub())
        pg.fill('#note', 'ok')
        pg.click('text=Submit request'); print(pg.inner_text('#resultText'))
        pg.click('text=New request'); print(repr(pg.input_value('#start')), pg.input_value('#type'))
    b.close()
