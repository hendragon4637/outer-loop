from playwright.sync_api import sync_playwright
U='file:///tmp/aq007x/run/V1_A0_r3/index.html'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto(U)
    pg.click('#submit'); print(pg.inner_text('#status'), pg.evaluate('document.activeElement.id'))
    pg.fill('#email','  a@fail.com '); pg.select_option('#freq','Monthly')
    pg.press('#email','Enter'); pg.press('#email','Enter')
    print(pg.inner_text('#status'), pg.is_disabled('#submit'))
    pg.wait_for_timeout(1000); print(pg.inner_text('#status'), pg.is_visible('#retry'), pg.input_value('#email'))
    pg.click('#retry'); pg.wait_for_timeout(1000); print(pg.inner_text('#content'))
    print(pg.evaluate('document.documentElement.scrollWidth'))
    pg.reload(); print(pg.input_value('#freq'))
    b.close()
