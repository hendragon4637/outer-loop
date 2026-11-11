from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/A2_N_r1/index.html')
    print(pg.inner_text('#count'),pg.inner_text('#filters'))
    pg.check('input[value=Tech]');pg.select_option('#city','Porto')
    print(pg.inner_text('#count'),pg.inner_text('#list'))
    pg.reload();print(pg.inner_text('#filters'))
    pg.fill('#q','zzz');print(pg.inner_text('#empty'))
    pg.click('#reset');print(pg.inner_text('#count'),pg.inner_text('#filters'))
    pg.select_option('#sort','City then name');print(pg.inner_text('#list').replace('\n',' '))
    print(pg.evaluate('document.documentElement.scrollWidth'))
    b.close()
