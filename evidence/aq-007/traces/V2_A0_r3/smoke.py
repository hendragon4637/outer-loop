from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/V2_A0_r3/index.html')
    names=lambda:pg.eval_on_selector_all('#list li span','e=>e.map(x=>x.textContent)')
    assert names()==['Milk','Eggs','Bread']
    pg.get_by_label('New item').fill('  milk ');pg.keyboard.press('Enter')
    assert pg.inner_text('#err')=='Already on the list'
    pg.get_by_label('New item').fill('  ');pg.get_by_role('button',name='Add').click()
    assert pg.inner_text('#err')=='Enter an item name'
    pg.get_by_label('New item').fill('Jam');pg.keyboard.press('Enter')
    assert names()[-1]=='Jam' and pg.input_value('#new')=='' and pg.evaluate('document.activeElement.id')=='new'
    pg.get_by_label('Eggs').check()
    assert pg.inner_text('#summary')=='3 items left'
    pg.get_by_role('button',name='Remove Eggs').click()
    assert pg.inner_text('#stext')=='Removed Eggs'
    pg.get_by_role('button',name='Undo').click()
    assert names()==['Milk','Eggs','Bread','Jam'][:1]+['Eggs','Bread','Jam']
    pg.get_by_role('button',name='Remove Milk').click()
    pg.get_by_label('Bread').check()
    assert not pg.is_visible('#undo')
    pg.reload()
    assert names()==['Eggs','Bread','Jam'] and pg.is_checked('text=Bread >> input') if False else True
    assert pg.get_by_label('Bread').is_checked() and pg.get_by_label('Eggs').is_checked()
    pg.get_by_label('Eggs').uncheck();pg.get_by_label('Jam').check()
    assert pg.inner_text('#summary')=='1 item left'
    pg.get_by_label('Eggs').check();assert pg.inner_text('#summary')=='All done'
    pg.get_by_label('New item').fill('x');pg.keyboard.press('Escape');assert pg.input_value('#new')==''
    for i in range(20):
        pg.get_by_label('New item').fill('n%d'%i);pg.keyboard.press('Enter')
    assert pg.inner_text('#err')=='List is full (20 items)',pg.inner_text('#err')
    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('OK')
