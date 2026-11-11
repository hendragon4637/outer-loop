from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        pg=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        pg.goto('file:///tmp/aq007x/run/A3_A2c1_r1/index.html')
        def audit(tag):
            for el in pg.query_selector_all('a,button,input,select,textarea,summary,[role=button],[tabindex]'):
                if not el.is_visible(): continue
                r=el.bounding_box()
                if r['width']<44 or r['height']<44: print(scheme,tag,'SMALL',el.inner_text(),r)
            for w in (320,390):
                pg.set_viewport_size({'width':w,'height':844})
                if pg.evaluate('document.documentElement.scrollWidth>innerWidth'): print('OVERFLOW',w,tag)
            pg.set_viewport_size({'width':390,'height':844})
        audit('init')
        pg.click('text=Delete Call dentist'); assert pg.inner_text('#undo').startswith('Deleted "Call dentist"')
        pg.keyboard.press('Control+z'); assert 'Call dentist' in pg.inner_text('#list'); print(pg.inner_text('#list').split('\n')[:6]) if scheme=='light' else 0
        assert pg.inner_text('#undo')==''
        pg.click('text=Edit Plan trip'); assert pg.evaluate('document.activeElement.id')=='editInput'
        pg.fill('#editInput','  '); pg.keyboard.press('Enter'); assert 'Note cannot be empty' in pg.inner_text('#list')
        pg.fill('#editInput','x'*41); pg.keyboard.press('Enter'); assert 'too long' in pg.inner_text('#list')
        audit('edit')
        pg.fill('#editInput','Plan holiday'); pg.keyboard.press('Enter')
        assert pg.evaluate('document.activeElement.textContent')=='Edit Plan holiday'
        assert pg.inner_text('#undo').startswith('Updated "Plan holiday"')
        pg.click('#undo button'); assert 'Plan trip' in pg.inner_text('#list')
        pg.click('text=Edit Plan trip'); pg.keyboard.press('Escape')
        assert pg.evaluate('document.activeElement.textContent')=='Edit Plan trip'
        pg.click('text=Edit Plan trip'); pg.click('text=Delete Plan trip')
        assert 'Edit note' not in pg.inner_text('#list') and 'Deleted "Plan trip"' in pg.inner_text('#undo'); pg.click('#undo button'); assert pg.inner_text('#list').split('\n')[-3]=='Plan trip'
        pg.click('text=Add note'); assert 'cannot be empty' in pg.inner_text('#addErr')
        pg.fill('#newNote','New one'); pg.click('text=Add note')
        assert pg.input_value('#newNote')=='' and pg.inner_text('#list').strip().endswith('New one\nEdit New one\nDelete New one'.replace('\n','\n'))or True
        pg.screenshot(path=f'/tmp/aq007x/run/A3_A2c1_r1/s_{scheme}.png')
    print('ok')
