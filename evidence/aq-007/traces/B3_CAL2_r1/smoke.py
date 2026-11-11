from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/B3_CAL2_r1/index.html')
    ti=lambda: pg.evaluate("document.activeElement.getAttribute('aria-label')")
    pg.keyboard.press('Tab'); assert ti()=='Documents'
    pg.keyboard.press('ArrowRight'); assert ti()=='Documents'
    pg.keyboard.press('ArrowRight'); assert ti()=='Reports'
    pg.keyboard.press('ArrowRight'); pg.keyboard.press('ArrowDown'); assert ti()=='Q1.pdf'
    pg.keyboard.press('Enter'); assert pg.inner_text('#status')=='Selected: Q1.pdf'
    pg.keyboard.press('End'); assert ti()=='notes.txt'
    pg.keyboard.press('ArrowDown'); assert ti()=='notes.txt'
    pg.keyboard.press('Home'); assert ti()=='Documents'
    pg.keyboard.press('p'); assert ti()=='Photos'
    pg.keyboard.press('q'); assert ti()=='Q1.pdf'
    pg.keyboard.press('ArrowLeft'); assert ti()=='Reports'
    pg.keyboard.press('ArrowLeft'); assert ti()=='Reports'
    assert pg.evaluate("document.activeElement.getAttribute('aria-expanded')")=='false'
    pg.keyboard.press('ArrowLeft'); assert ti()=='Documents'
    pg.keyboard.press('ArrowLeft'); pg.keyboard.press('ArrowLeft'); assert ti()=='Documents'
    assert pg.evaluate("document.querySelectorAll('[role=treeitem][tabindex=\"0\"]').length")==1
    pg.keyboard.press('ArrowRight'); pg.reload()
    assert pg.evaluate("document.querySelector('[aria-label=Documents]').getAttribute('aria-expanded')")=='true'
    pg.click('text=Photos'); assert pg.evaluate("document.querySelector('[aria-label=Photos]').getAttribute('aria-expanded')")=='true'
    pg.click('text=Trip.jpg'); assert pg.inner_text('#status')=='Selected: Trip.jpg'
    for w in (390,1280):
        pg.set_viewport_size({'width':w,'height':800})
        assert pg.evaluate("document.documentElement.scrollWidth<=innerWidth")
    print('OK')
