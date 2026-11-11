from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A3_CAL_r1/index.html')
    titles=lambda:pg.eval_on_selector_all('li .title','e=>e.map(x=>x.textContent)')
    assert titles()==['Buy stamps','Call dentist','Plan trip']
    pg.fill('#newNote','X');pg.click('text=Add note');assert titles()[-1]=='X'
    assert pg.input_value('#newNote')==''
    pg.click('text=Add note');assert pg.locator('#addErr').text_content()=='Note cannot be empty'
    pg.click('button:text-is("Delete Call dentist")')
    assert 'Deleted "Call dentist"' in pg.inner_text('#status')
    pg.click('#status button');assert titles()==['Buy stamps','Call dentist','Plan trip','X'],titles()
    pg.click('button:text-is("Edit Plan trip")')
    assert pg.evaluate('document.activeElement.value')=='Plan trip'
    pg.fill('#edit-3','');pg.keyboard.press('Enter');assert 'Note cannot be empty' in pg.inner_text('li:nth-child(3)')
    pg.fill('#edit-3','Plan holiday');pg.keyboard.press('Enter')
    assert 'Updated "Plan holiday"' in pg.inner_text('#status')
    assert pg.evaluate('document.activeElement.textContent')=='Edit Plan holiday'
    pg.click('#status button');assert titles()[2]=='Plan trip' and pg.inner_text('#status')==''
    pg.click('button:text-is("Edit Plan trip")');pg.keyboard.press('Escape')
    assert pg.evaluate('document.activeElement.textContent')=='Edit Plan trip'
    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('OK')
