from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto('file:///tmp/aq007x/run/B3_A0_r1/index.html')
    def foc(): return pg.evaluate("document.activeElement.getAttribute('aria-label')")
    pg.keyboard.press('Tab'); assert foc()=='Documents'
    pg.keyboard.press('ArrowRight'); assert foc()=='Documents'
    pg.keyboard.press('ArrowRight'); assert foc()=='Reports'
    pg.keyboard.press('ArrowRight'); pg.keyboard.press('ArrowDown'); assert foc()=='Q1.pdf'
    pg.keyboard.press('Enter'); assert 'Selected: Q1.pdf' in pg.inner_text('#status')
    pg.keyboard.press('ArrowLeft'); assert foc()=='Reports'
    pg.keyboard.press('End'); assert foc()=='notes.txt'
    pg.keyboard.press('Home'); assert foc()=='Documents'
    pg.keyboard.press('p'); assert foc()=='Photos'
    pg.keyboard.press('q'); assert foc()=='Q1.pdf'
    pg.reload()
    assert pg.evaluate("document.querySelector('[aria-label=Reports]').getAttribute('aria-expanded')")=='true'
    assert pg.evaluate("document.querySelectorAll('[role=treeitem][tabindex=\"0\"]').length")==1
    pg.click('text=Photos'); assert foc()=='Photos'
    assert pg.evaluate("document.documentElement.scrollWidth<=innerWidth")
    print('OK')
    b.close()
