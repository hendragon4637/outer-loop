from playwright.sync_api import sync_playwright
def titles(p): return p.eval_on_selector_all('#list .title','e=>e.map(x=>x.textContent)')
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        p=b.new_page(viewport={'width':390,'height':844},color_scheme=scheme)
        p.goto('file:///tmp/aq007x/run/A3_A2c1_r3/index.html')
        assert titles(p)==['Buy stamps','Call dentist','Plan trip']
        p.click('text=Edit Call dentist'); assert p.evaluate('document.activeElement.id')=='editInput'
        p.fill('#editInput','  '); p.keyboard.press('Enter')
        assert 'Note cannot be empty' in p.inner_text('#editErr')
        p.fill('#editInput','x'*41); p.click('text=Save'); assert 'too long' in p.inner_text('#editErr')
        p.fill('#editInput','Call Bob'); p.keyboard.press('Enter')
        assert p.inner_text('#status').startswith('Updated "Call Bob"')
        assert p.evaluate('document.activeElement.textContent')=='Edit Call Bob'
        p.click('text=Edit Call Bob'); p.keyboard.press('Escape')
        assert p.evaluate('document.activeElement.textContent')=='Edit Call Bob'
        p.click('text=Undo'); assert titles(p)[1]=='Call dentist' and p.inner_text('#status')==''
        p.click('text=Delete Buy stamps'); assert titles(p)==['Call dentist','Plan trip']
        p.keyboard.press('Control+z'); assert titles(p)==['Buy stamps','Call dentist','Plan trip']
        p.click('text=Edit Plan trip'); p.click('text=Cancel')
        p.click('text=Add note'); assert 'cannot be empty' in p.inner_text('#addErr')
        p.fill('#newNote','  New one '); p.click('text=Add note')
        assert titles(p)[-1]=='New one' and p.input_value('#newNote')==''
        p.click('text=Edit New one'); p.click('text=Delete Call dentist') if False else None
        p.screenshot(path=f'shots/smoke_{scheme}.png')
        for w in (320,390):
            p.set_viewport_size({'width':w,'height':844})
            assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        p.set_viewport_size({'width':390,'height':844})
        p.click('text=Delete Plan trip')
        for e in p.query_selector_all('a,button,input,select,textarea,[tabindex]'):
            if not e.is_visible(): continue
            r=e.bounding_box(); fs=e.evaluate('x=>getComputedStyle(x).fontSize')
            if r['width']<44 or r['height']<44 or float(fs[:-2])<14: print(scheme,'BAD',e.inner_text(),r,fs)
        p.close()
    b.close(); print('ok')
