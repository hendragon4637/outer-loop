from playwright.sync_api import sync_playwright
import os
u='file:///tmp/aq007x/run/B2_CAL2_r1/index.html'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto(u)
    t=lambda:pg.inner_text('#sum')
    print(t())
    assert 'Subtotal: $89.00' in t() and 'Shipping: $0.00' in t() and 'Tax: $7.12' in t() and 'Total: $96.12' in t()
    pg.fill('#promo','save10');pg.click('#apply');print(pg.inner_text('#msg'));print(t())
    pg.fill('#q-Pen','2.5');pg.dispatch_event('#q-Pen','change');print(pg.inner_text('.err'))
    pg.check('#gift');print(t())
    pg.fill('#q-Pen','9');pg.dispatch_event('#q-Pen','change')
    pg.fill('#promo','fiveoff');pg.click('#apply')
    pg.click('text=Remove Bag');pg.click('text=Remove Notebook');print(pg.inner_text('#msg'),'|',t())
    pg.fill('#promo','FIVEOFF');pg.click('#apply');print(pg.inner_text('#msg'))
    pg.fill('#q-Pen','1');pg.dispatch_event('#q-Pen','change');pg.fill('#promo','x');pg.click('#apply');print(pg.inner_text('#msg'))
    pg.reload();print(t(), pg.is_checked('#gift'))
    print('scrollW',pg.evaluate('document.documentElement.scrollWidth'))
    pg.click('text=Remove Pen');print(pg.inner_text('body')[:60], pg.is_visible('#panel'))
    b.close()
