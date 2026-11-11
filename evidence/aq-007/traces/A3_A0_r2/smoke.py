from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800});pg.goto('file:///tmp/aq007x/run/A3_A0_r2/index.html')
    titles=lambda:pg.locator('.t').all_inner_texts()
    pg.get_by_role('button',name='Delete Call dentist').click()
    assert titles()==['Buy stamps','Plan trip'];assert 'Deleted "Call dentist"' in pg.locator('#status').inner_text()
    pg.keyboard.press('Control+z');assert titles()==['Buy stamps','Call dentist','Plan trip'];assert pg.locator('#status').inner_text()==''
    pg.get_by_role('button',name='Edit Plan trip').click()
    assert pg.evaluate('document.activeElement.value')=='Plan trip'
    pg.fill('#edit-3','');pg.keyboard.press('Enter');assert 'Note cannot be empty' in pg.inner_text('li:nth-child(3)')
    pg.fill('#edit-3','x'*41);pg.keyboard.press('Enter');assert 'too long' in pg.inner_text('li:nth-child(3)')
    pg.fill('#edit-3','  Trip  ');pg.keyboard.press('Enter')
    assert titles()[2]=='Trip';assert pg.evaluate('document.activeElement.textContent')=='Edit Trip'
    pg.get_by_role('button',name='Undo').click();assert titles()[2]=='Plan trip'
    pg.get_by_role('button',name='Edit Buy stamps').click();pg.keyboard.press('Escape')
    assert pg.evaluate('document.activeElement.textContent')=='Edit Buy stamps'
    pg.get_by_role('button',name='Edit Buy stamps').click()
    pg.get_by_role('button',name='Delete Call dentist').click();assert pg.locator('.edit').count()==1
    pg.get_by_role('button',name='Edit Plan trip').click();
    assert pg.locator('.edit').count()==1
    pg.get_by_role('button',name='Cancel').click()
    pg.get_by_label('New note').fill('');pg.get_by_role('button',name='Add note').click();assert 'cannot be empty' in pg.inner_text('#adderr')
    pg.get_by_label('New note').fill('Z');pg.get_by_role('button',name='Add note').click()
    assert titles()[-1]=='Z' and pg.get_by_label('New note').input_value()==''
    for w in (390,1280):
        pg.set_viewport_size({'width':w,'height':800});assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('OK')
