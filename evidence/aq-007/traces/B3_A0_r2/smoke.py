from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto('file:///tmp/aq007x/run/B3_A0_r2/index.html')
    def foc(): return pg.evaluate("document.activeElement.getAttribute('aria-label')||document.activeElement.textContent.trim()")
    pg.keyboard.press('Tab'); assert foc()=='Documents',foc()
    pg.keyboard.press('ArrowRight'); pg.keyboard.press('ArrowRight'); assert foc()=='Reports'
    pg.keyboard.press('ArrowRight'); pg.keyboard.press('ArrowRight'); assert foc()=='Q1.pdf'
    pg.keyboard.press('Enter'); assert 'Selected: Q1.pdf' in pg.inner_text('#status')
    pg.keyboard.press('ArrowLeft'); assert foc()=='Reports'
    pg.keyboard.press('End'); assert foc()=='notes.txt'
    pg.keyboard.press('Home'); assert foc()=='Documents'
    pg.keyboard.press('p'); assert foc()=='Photos'
    pg.keyboard.press('n'); assert foc()=='notes.txt'
    pg.keyboard.press('d'); assert foc()=='Documents'
    pg.reload(); print(pg.evaluate("[...document.querySelectorAll('[aria-expanded=true]')].map(e=>e.getAttribute('aria-label'))"))
    print(pg.evaluate("document.querySelectorAll('[tabindex=\"0\"]').length"), pg.evaluate("document.documentElement.scrollWidth<=innerWidth"))
    pg.click('text=Photos'); pg.click('text=Trip.jpg'); print(pg.inner_text('#status'))
    print('ok')
