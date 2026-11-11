from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800});pg.goto('file:///tmp/aq007x/run/A4_N_r1/index.html')
    print('hscroll390',pg.evaluate('document.documentElement.scrollWidth>innerWidth'))
    pg.click('text=Sort by Age');print(pg.inner_text('tbody').replace('\n',' '),pg.get_attribute('#thAge','aria-sort'))
    pg.click('text=Sort by Age');print(pg.get_attribute('#thAge','aria-sort'))
    pg.select_option('[aria-label="Role for Bo"]','Manager');print(pg.inner_text('#summary'))
    pg.fill('[aria-label="Age for Ana"]','5');pg.dispatch_event('[aria-label="Age for Ana"]','change');print(pg.inner_text('tbody').count('Age must be'))
    pg.fill('#newName','ana');pg.click('#addBtn');print(pg.inner_text('#addErr'))
    pg.fill('#newName','Ed');pg.fill('#newAge','20');pg.click('#addBtn');print(pg.inner_text('tbody').replace('\n',' '))
    b.close()
