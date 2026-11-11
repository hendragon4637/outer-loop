from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800}); pg.goto('file:///tmp/aq007x/run/A3_N_r1/index.html')
        print(w,'scrollW',pg.evaluate('document.documentElement.scrollWidth'))
        pg.click('text="Delete Call dentist"'); print(pg.inner_text('#status'))
        pg.keyboard.press('Control+z'); print(pg.inner_text('#list').split('\n'))
        pg.click('text="Edit Plan trip"'); pg.fill('#editinp','');pg.keyboard.press('Enter'); print(pg.inner_text('#list'))
        pg.fill('#editinp','x'*41);pg.keyboard.press('Enter');print('too long' in pg.inner_text('#list'))
        pg.fill('#editinp',' Trip 2 ');pg.keyboard.press('Enter');print(pg.evaluate('document.activeElement.textContent'),pg.inner_text('#status'))
        pg.click('#status .btn');print(pg.inner_text('#list').split('\n'))
        pg.click('text="Edit Buy stamps"');pg.keyboard.press('Escape');print(pg.evaluate('document.activeElement.textContent'))
        pg.fill('#new','');pg.click('#add');print(pg.inner_text('#adderr'))
        pg.fill('#new','Foo');pg.click('#add');print(pg.inner_text('#list').split('\n')[-5:])
    b.close()
