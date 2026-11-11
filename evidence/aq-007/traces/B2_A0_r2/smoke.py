from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800})
        pg.goto('file:///tmp/aq007x/run/B2_A0_r2/index.html')
        print(w,'scrollW',pg.evaluate('document.documentElement.scrollWidth'))
    pg.evaluate('localStorage.clear()');pg.reload()
    t=lambda:pg.inner_text('#summary')
    print(t())  # sub 25+16+48=89 ship0 tax 7.12 total 96.12
    pg.fill('#code','fiveoff');pg.click('text=Apply');print(pg.inner_text('#pmsg'),'|',t())
    pg.fill('#code','save10');pg.click('text=Apply');print(pg.inner_text('#pmsg'),'|',t())
    pg.check('#gift');print(t())
    pg.fill('#code','bad');pg.click('text=Apply');print(pg.inner_text('#pmsg'))
    pg.reload();print('reload',t())
    pg.fill('#code','fiveoff');pg.click('text=Apply')
    pg.fill('[aria-hidden]' if False else 'label:has-text("Quantity for Bag") input','12');pg.dispatch_event('label:has-text("Quantity for Bag") input','change');print(pg.inner_text('body')[:200])
    pg.click('text=Remove Bag');print(pg.inner_text('#pmsg'),'|',t())
    pg.click('text=Remove Pen');pg.click('text=Remove Notebook');print(pg.inner_text('body'))
    b.close()
