from playwright.sync_api import sync_playwright
U='file:///tmp/aq007x/run/V3_A0_r3/index.html'
def st(p):
    return p.evaluate("[...document.querySelectorAll('[role=tab]')].map(t=>t.getAttribute('aria-selected')+t.tabIndex)"), p.evaluate("[...document.querySelectorAll('[role=tabpanel]')].map(t=>!t.hidden)"), p.evaluate("document.activeElement.id"), p.evaluate("location.hash")
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        p=b.new_page(viewport={'width':w,'height':800}); p.goto(U)
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),w
    p=b.new_page(); p.goto(U); print(st(p))
    p.focus('#tab-billing')
    for k in ['ArrowLeft','ArrowRight','End','Home','ArrowDown','ArrowUp','ArrowRight']:
        p.keyboard.press(k); print(k,st(p))
    p.keyboard.press('Tab'); print('Tab',p.evaluate("document.activeElement.id"))
    p.click('#tab-shipping'); print(st(p))
    p.evaluate("location.hash='#security'"); p.wait_for_timeout(100); print(st(p))
    q=b.new_page(); q.goto(U+'#shipping'); print(st(q))
    b.close()
