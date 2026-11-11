from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A3_A0_r3/index.html')
    titles=lambda:pg.locator('li').evaluate_all('l=>l.map(x=>x.dataset.t||x.querySelector(".title")&&x.querySelector(".title").textContent)')
    assert titles()==['Buy stamps','Call dentist','Plan trip']
    pg.click('text=Delete Call dentist'); assert titles()==['Buy stamps','Plan trip']
    assert 'Deleted "Call dentist"' in pg.inner_text('#status')
    pg.keyboard.press('Control+z'); assert titles()==['Buy stamps','Call dentist','Plan trip']
    assert pg.inner_text('#status')==''
    pg.click('text=Edit Plan trip')
    assert pg.evaluate('document.activeElement.id').startswith('edit-')
    pg.fill('#edit-3',''); pg.keyboard.press('Enter')
    assert 'Note cannot be empty' in pg.inner_text('li:nth-child(3)')
    pg.fill('#edit-3','x'*41); pg.keyboard.press('Enter')
    assert 'too long (max 40)' in pg.inner_text('li:nth-child(3)')
    pg.fill('#edit-3','  Plan trip 2 '); pg.keyboard.press('Enter')
    assert titles()[2]=='Plan trip 2'
    assert pg.evaluate('document.activeElement.textContent')=='Edit Plan trip 2'
    assert 'Updated "Plan trip 2"' in pg.inner_text('#status')
    pg.click('text=Undo'); assert titles()[2]=='Plan trip'
    pg.click('text=Edit Plan trip'); pg.keyboard.press('Escape')
    assert pg.evaluate('document.activeElement.textContent')=='Edit Plan trip'
    pg.click('text=Edit Buy stamps'); pg.click('text=Delete Buy stamps')
    assert pg.locator('input').count()==1 and titles()==['Call dentist','Plan trip']
    pg.keyboard.press('Control+z'); assert titles()[0]=='Buy stamps'
    pg.fill('#newnote','  '); pg.click('text=Add note'); assert 'Note cannot be empty' in pg.inner_text('#adderr')
    pg.fill('#newnote','Water plants'); pg.click('text=Add note')
    assert titles()[-1]=='Water plants' and pg.input_value('#newnote')==''
    for w in (390,1280):
        pg.set_viewport_size({'width':w,'height':800})
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('OK'); b.close()
