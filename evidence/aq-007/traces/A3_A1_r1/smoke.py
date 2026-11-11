from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A3_A1_r1/index.html')
    titles=lambda:pg.eval_on_selector_all('li .title:not(div)','e=>e.map(x=>x.textContent)')
    assert titles()==['Buy stamps','Call dentist','Plan trip']
    pg.click('text=Delete Call dentist'); assert titles()==['Buy stamps','Plan trip']
    assert 'Deleted "Call dentist"' in pg.inner_text('#status')
    pg.keyboard.press('Control+z'); assert titles()==['Buy stamps','Call dentist','Plan trip'], titles()
    assert pg.inner_text('#status')==''
    pg.click('text=Edit Plan trip'); assert pg.evaluate('document.activeElement.value')=='Plan trip'
    pg.fill('li.editing input','  '); pg.keyboard.press('Enter')
    assert 'Note cannot be empty' in pg.inner_text('li.editing')
    pg.fill('li.editing input','x'*41); pg.keyboard.press('Enter')
    assert 'too long' in pg.inner_text('li.editing')
    pg.fill('li.editing input','Plan big trip'); pg.keyboard.press('Enter')
    assert titles()[2]=='Plan big trip'
    assert pg.evaluate('document.activeElement.textContent')=='Edit Plan big trip'
    assert 'Updated "Plan big trip"' in pg.inner_text('#status')
    pg.click('#undoBtn'); assert titles()[2]=='Plan trip'
    pg.click('text=Edit Buy stamps'); pg.keyboard.press('Escape')
    assert pg.evaluate('document.activeElement.textContent')=='Edit Buy stamps'
    pg.click('text=Edit Buy stamps'); pg.click('text=Delete Buy stamps'); assert titles()==['Call dentist','Plan trip']; assert pg.locator('li.editing').count()==0
    pg.click('#undoBtn'); assert titles()[0]=='Buy stamps'
    pg.click('text=Add note'); assert 'Note cannot be empty' in pg.inner_text('#addErr')
    pg.fill('#newNote','Water plants'); pg.keyboard.press('Enter'); assert titles()[-1]=='Water plants'; assert pg.input_value('#newNote')==''
    for w in (320,390,1280):
        pg.set_viewport_size({'width':w,'height':800}); assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
    print('ok')
