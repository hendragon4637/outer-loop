import threading, http.server, socketserver, functools, sys, re
from playwright.sync_api import sync_playwright, expect
D='/tmp/g7arms/w1/out'
H=functools.partial(http.server.SimpleHTTPRequestHandler,directory=D)
H.log_message=lambda *a:None
srv=socketserver.TCPServer(('127.0.0.1',0),H);port=srv.server_address[1]
threading.Thread(target=srv.serve_forever,daemon=True).start()
URL=f'http://127.0.0.1:{port}/index.html'
res=[]
def ok(n,c):
    res.append((n,bool(c)));print(('PASS ' if c else 'FAIL ')+n)
def st(p,i): return p.locator(f'[data-testid=reminder][data-id={i}]')
with sync_playwright() as pw:
    b=pw.chromium.launch();ctx=b.new_context(viewport={'width':390,'height':800});p=ctx.new_page()
    reqs=[];p.on('request',lambda r:reqs.append(r.url));errs=[];p.on('pageerror',lambda e:errs.append(str(e)))
    p.goto(URL)
    ok('missed list has r1,r2 missed',p.locator('[data-testid=reminder-list-missed] [data-testid=reminder][data-state=missed]').count()==2)
    ok('upcoming list has 3 upcoming',p.locator('[data-testid=reminder-list-upcoming] [data-testid=reminder][data-state=upcoming]').count()==3)
    ok('no missed inside upcoming',p.locator('[data-testid=reminder-list-upcoming] [data-state=missed]').count()==0)
    ok('each reminder has 3 actions',all(st(p,f'r{i}').locator('[data-testid^=action-]').count()==3 for i in range(1,6)))
    ok('no empty/undo/confirm initially',p.locator('[data-testid=empty-state],[data-testid=undo],[data-testid=confirm-skip]').count()==0)
    # skip flow
    st(p,'r1').locator('[data-testid=action-skip]').click()
    ok('confirm shown, state unchanged',p.locator('[data-testid=confirm-skip]').count()==1 and st(p,'r1').get_attribute('data-state')=='missed')
    ok('status announces skip prompt','Skip' in p.locator('[data-testid=status]').inner_text())
    p.locator('[data-testid=cancel-skip]').click()
    ok('cancel keeps state',st(p,'r1').get_attribute('data-state')=='missed' and p.locator('[data-testid=confirm-skip]').count()==0)
    st(p,'r1').locator('[data-testid=action-skip]').click();p.keyboard.press('Escape')
    ok('escape cancels',st(p,'r1').get_attribute('data-state')=='missed' and p.locator('[data-testid=confirm-skip]').count()==0)
    st(p,'r1').locator('[data-testid=action-skip]').click();p.locator('[data-testid=confirm-skip]').click()
    ok('confirm skips',st(p,'r1').get_attribute('data-state')=='skipped')
    ok('undo visible once',p.locator('[data-testid=undo]').count()==1)
    p.locator('[data-testid=undo]').click()
    ok('undo restores missed in missed list',p.locator('[data-testid=reminder-list-missed] [data-testid=reminder][data-id=r1][data-state=missed]').count()==1 and p.locator('[data-testid=undo]').count()==0)
    # take + undo
    st(p,'r3').locator('[data-testid=action-taken]').click()
    ok('take r3',st(p,'r3').get_attribute('data-state')=='taken')
    p.locator('[data-testid=undo]').click()
    ok('undo take restores upcoming',st(p,'r3').get_attribute('data-state')=='upcoming')
    # snooze
    st(p,'r2').locator('[data-testid=action-snooze]').click()
    ok('snooze r2 -> snoozed, in upcoming list, 14:15',st(p,'r2').get_attribute('data-state')=='snoozed' and p.locator('[data-testid=reminder-list-upcoming] [data-testid=reminder][data-id=r2]').count()==1 and '14:15' in st(p,'r2').inner_text() and '14:15' in p.locator('[data-testid=status]').inner_text())
    ok('snoozed sorted before r3 (14:15<15:00)',p.locator('[data-testid=reminder-list-upcoming] [data-testid=reminder]').first.get_attribute('data-id')=='r2')
    # empty state
    for i in range(1,6):
        st(p,f'r{i}').locator('[data-testid=action-taken]').click()
    ok('empty-state with text',p.locator('[data-testid=empty-state]').count()==1 and len(p.locator('[data-testid=empty-state]').inner_text())>10)
    ok('5 undo buttons',p.locator('[data-testid=undo]').count()==5)
    st(p,'r4').locator('[data-testid=undo]').click()
    ok('empty-state gone after undo',p.locator('[data-testid=empty-state]').count()==0)
    ok('no external requests',all(u.startswith(f'http://127.0.0.1:{port}/') for u in reqs))
    ok('no page errors',not errs)
    for w in (390,768,1440):
        p.set_viewport_size({'width':w,'height':900});p.reload()
        ok(f'no horizontal scroll @{w}',p.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth'))
        small=p.evaluate("[...document.querySelectorAll('button')].filter(b=>{const r=b.getBoundingClientRect();return r.height<44||r.width<44}).length")
        ok(f'all buttons >=44px @{w}',small==0)
        p.screenshot(path=f'shot-{w}.png',full_page=True)
    # keyboard-only flow
    p.reload();p.keyboard.press('Tab')
    foc=p.evaluate("document.activeElement.dataset.testid");ok('tab reaches action-taken first ('+str(foc)+')',foc=='action-taken')
    p.keyboard.press('Enter');ok('keyboard take works',st(p,'r1').get_attribute('data-state')=='taken')
    b.close()
bad=[n for n,c in res if not c];print('TOTAL',len(res),'FAILED',len(bad),bad)
