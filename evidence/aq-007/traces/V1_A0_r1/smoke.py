from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800})
        pg.goto('file:///tmp/aq007x/run/V1_A0_r1/index.html')
        print(w,'hscroll',pg.evaluate('document.documentElement.scrollWidth>innerWidth'))
        pg.click('#submit'); print(pg.inner_text('#status'), pg.evaluate('document.activeElement.id'))
        pg.fill('#email','a@fail.com'); pg.select_option('#freq','Monthly'); pg.click('#submit')
        pg.wait_for_timeout(200); print(pg.inner_text('#status'), pg.is_disabled('#submit'))
        pg.wait_for_timeout(900); print(pg.inner_text('#status'), pg.is_visible('#retry'), pg.input_value('#email'))
        pg.click('#retry'); pg.wait_for_timeout(1000); print(pg.inner_text('#content'))
        pg2=b.new_page(); pg2.goto('file:///tmp/aq007x/run/V1_A0_r1/index.html')
        pg2.fill('#email','x@y.io'); pg2.click('#submit'); pg2.wait_for_timeout(1000); print(pg2.inner_text('#content'))
    b.close()
