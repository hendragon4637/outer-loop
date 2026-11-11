from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for w in (390,1280):
        pg=b.new_page(viewport={'width':w,'height':800}); pg.goto('file:///tmp/aq007x/run/A3_A1_r3/index.html')
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        titles=lambda: pg.eval_on_selector_all('.title','e=>e.map(x=>x.textContent)')
        pg.click('text=Delete Call dentist'); assert titles()==['Buy stamps','Plan trip']
        assert 'Deleted "Call dentist"' in pg.inner_text('#status')
        pg.keyboard.press('Control+z'); assert titles()==['Buy stamps','Call dentist','Plan trip']; assert not pg.is_visible('#status')
        pg.click('button:text-is("Edit Plan trip")'); assert pg.evaluate('document.activeElement.value')=='Plan trip'
        pg.fill('#edit-3','  '); pg.keyboard.press('Enter'); assert 'Note cannot be empty' in pg.inner_text('ul')
        pg.fill('#edit-3','x'*41); pg.keyboard.press('Enter'); assert 'too long' in pg.inner_text('ul')
        pg.fill('#edit-3','Trip'); pg.keyboard.press('Enter')
        assert pg.evaluate('document.activeElement.textContent')=='Edit Trip'; assert 'Updated "Trip"' in pg.inner_text('#status')
        pg.click('#undo-btn'); assert titles()[2]=='Plan trip'
        pg.click('button:text-is("Edit Plan trip")'); pg.keyboard.press('Escape'); assert pg.evaluate('document.activeElement.textContent')=='Edit Plan trip'
        pg.click('button:text-is("Edit Plan trip")'); pg.click('button:text-is("Delete Plan trip")'); assert pg.locator('#edit-3').count()==0
        pg.keyboard.press('Control+z'); assert titles()[2]=='Plan trip'
        pg.fill('#new-note','  '); pg.click('#add-btn'); assert 'Note cannot be empty' in pg.inner_text('#add-err')
        pg.fill('#new-note',' Water plants '); pg.click('#add-btn'); assert titles()[-1]=='Water plants' and pg.input_value('#new-note')==''
        small=pg.evaluate("[...document.querySelectorAll('button,input')].filter(e=>{if(!e.offsetParent)return false;let r=e.getBoundingClientRect();return r.height<44||r.width<44}).length"); assert small==0
    print('OK')
