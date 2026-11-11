from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A3_CAL2_r1/index.html')
    titles=lambda:pg.locator('li .title').all_inner_texts()
    assert titles()==['Buy stamps','Call dentist','Plan trip']
    pg.click('text=Delete Call dentist'); assert pg.inner_text('#status').startswith('Deleted "Call dentist"')
    pg.click('button:has-text("Undo")'); assert titles()==['Buy stamps','Call dentist','Plan trip']; assert pg.inner_text('#status')==''
    pg.click('text=Edit Plan trip'); assert pg.evaluate('document.activeElement.getAttribute("aria-label")')=='Edit note'
    pg.fill('[aria-label="Edit note"]','  '); pg.keyboard.press('Enter'); assert 'Note cannot be empty' in pg.inner_text('li:nth-child(3)')
    pg.fill('[aria-label="Edit note"]','x'*41); pg.keyboard.press('Enter'); assert 'too long' in pg.inner_text('li:nth-child(3)')
    pg.fill('[aria-label="Edit note"]','Plan holiday'); pg.keyboard.press('Enter')
    assert titles()[2]=='Plan holiday'; assert 'Edit Plan holiday' in pg.evaluate('document.activeElement.textContent')
    assert pg.inner_text('#status').startswith('Updated "Plan holiday"')
    pg.keyboard.press('Control+z'); assert titles()[2]=='Plan trip'
    pg.click('text=Edit Buy stamps'); pg.keyboard.press('Escape'); assert 'Edit Buy stamps' in pg.evaluate('document.activeElement.textContent')
    pg.click('text=Edit Buy stamps'); pg.click('text=Delete Buy stamps'); assert pg.locator('[aria-label="Edit note"]').count()==0
    pg.keyboard.press('Control+z'); assert titles()[0]=='Buy stamps'
    pg.fill('#newNote',''); pg.click('text=Add note'); assert 'cannot be empty' in pg.inner_text('#addErr')
    pg.fill('#newNote','  Water plants '); pg.click('text=Add note'); assert titles()[-1]=='Water plants'; assert pg.input_value('#newNote')==''
    for w in (390,1280):
        pg.set_viewport_size({'width':w,'height':800}); assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('OK'); b.close()
