from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto('file:///tmp/aq007x/run/B4_N_r1/index.html')
    print('scroll390',pg.evaluate('document.documentElement.scrollWidth'))
    print('dis',pg.is_disabled('#email'),pg.is_disabled('#digest'))
    pg.check('#enabled'); pg.check('#email'); print('emailrow',pg.is_visible('#emailAddr'),pg.is_disabled('#digest'))
    pg.click('#save'); print(pg.inner_text('#msg'),pg.evaluate('document.activeElement.id'))
    pg.fill('#emailAddr','a@b.co'); pg.check('#quiet'); pg.fill('#to','22:00'); pg.click('#save'); print(pg.inner_text('#msg'))
    pg.fill('#to','07:00'); pg.click('#save'); print(pg.inner_text('#msg'),pg.is_visible('#dirty'))
    pg.reload(); print('restored',pg.is_checked('#email'),pg.input_value('#emailAddr'))
    pg.click('#reset'); print(pg.is_checked('#enabled'),pg.is_visible('#dirty'),pg.evaluate("localStorage.getItem('notifSettings')"))
    b.close()
