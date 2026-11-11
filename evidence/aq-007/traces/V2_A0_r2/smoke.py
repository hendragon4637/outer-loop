from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/V2_A0_r2/index.html')
    t=lambda s:pg.inner_text(s)
    assert t('#sum')=='3 items left'
    pg.fill('#ni','  ');pg.press('#ni','Enter');assert t('#err')=='Enter an item name'
    pg.fill('#ni','milk');pg.click('text=Add');assert t('#err')=='Already on the list'
    pg.fill('#ni','Tea');pg.press('#ni','Enter')
    assert pg.eval_on_selector('#ni','e=>e.value==""' ) and pg.evaluate('document.activeElement.id')=='ni'
    assert pg.eval_on_selector_all('li span','e=>e.map(x=>x.textContent).join()')=='Milk,Eggs,Bread,Tea'
    pg.check('label:has-text("Eggs") input');assert t('#sum')=='3 items left'
    pg.click('button:has-text("Remove Milk")');assert 'Removed Milk' in t('#st')
    pg.click('button:has-text("Undo")')
    assert pg.eval_on_selector_all('li span','e=>e.map(x=>x.textContent).join()')=='Milk,Eggs,Bread,Tea'
    pg.reload()
    assert pg.eval_on_selector_all('li span','e=>e.map(x=>x.textContent).join()')=='Milk,Eggs,Bread,Tea'
    assert pg.is_checked('label:has-text("Eggs") input')
    for n in ['Milk','Eggs','Bread','Tea']:
        pg.click('button:has-text("Remove %s")'%n)
    assert t('#sum')=='All done'
    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('OK')
    b.close()
