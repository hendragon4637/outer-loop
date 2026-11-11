from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800})
        pg.goto('file:///tmp/aq007x/run/A3_A0_r1/index.html')
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        titles=lambda:pg.eval_on_selector_all('.title','e=>e.map(x=>x.textContent)')
        pg.click('text=Delete Call dentist'); assert 'Deleted "Call dentist"' in pg.inner_text('#status')
        pg.keyboard.press('Control+z'); assert titles()==['Buy stamps','Call dentist','Plan trip'],titles()
        assert pg.inner_text('#status')==''
        pg.click('text=Edit Plan trip'); pg.wait_for_timeout(100); assert pg.evaluate('document.activeElement.id')
        pg.fill('#edit-3',''); pg.keyboard.press('Enter'); assert 'Note cannot be empty' in pg.inner_text('li:last-child')
        pg.fill('#edit-3','x'*41); pg.keyboard.press('Enter'); assert 'too long' in pg.inner_text('li:last-child')
        pg.wait_for_timeout(100); pg.fill('#edit-3','  Plan trip now '); pg.keyboard.press('Enter')
        assert pg.evaluate('document.activeElement.textContent')=='Edit Plan trip now'
        assert 'Updated "Plan trip now"' in pg.inner_text('#status')
        pg.click('text=Undo'); assert titles()[2]=='Plan trip'
        pg.click('text=Edit Buy stamps'); pg.wait_for_timeout(100); pg.keyboard.press('Escape')
        assert pg.evaluate('document.activeElement.textContent')=='Edit Buy stamps'
        pg.click('text=Edit Buy stamps'); pg.click('text=Delete Call dentist'); pg.click('text=Delete Plan trip')
        pg.click('text=Add note'); assert 'cannot be empty' in pg.inner_text('#adderr')
        pg.fill('#newnote','  New one '); pg.click('text=Add note')
        assert titles()[-1]=='New one' and pg.input_value('#newnote')==''
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('OK')
