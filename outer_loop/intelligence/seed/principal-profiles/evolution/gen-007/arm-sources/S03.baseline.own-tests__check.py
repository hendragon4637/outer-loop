import sys, json, http.server, threading, functools, os
from playwright.sync_api import sync_playwright
OUT='/tmp/g7b/w6/out'
H=functools.partial(http.server.SimpleHTTPRequestHandler,directory=OUT)
H.log_message=lambda *a:None
srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),H);threading.Thread(target=srv.serve_forever,daemon=True).start()
URL=f'http://127.0.0.1:{srv.server_port}/index.html'
res=[]
def ok(name,cond,extra=''):
    res.append((name,bool(cond)));print(('PASS ' if cond else 'FAIL ')+name,extra)
def T(p,i): return p.locator(f'[data-id="{i}"]')
def st(p,i): return T(p,i).get_attribute('data-state')
with sync_playwright() as pw:
    b=pw.chromium.launch()
    reqs=[]
    def fresh(w=390,h=800,scheme='light'):
        c=b.new_context(viewport={'width':w,'height':h},color_scheme=scheme);p=c.new_page()
        p.on('request',lambda r:reqs.append(r.url) if not r.url.startswith('http://127.0.0.1') else None)
        errs=[];p.on('pageerror',lambda e:errs.append(str(e)));p.goto(URL);p.errs=errs;return p
    p=fresh()
    ok('5 reminders',p.get_by_test_id('reminder').count()==5)
    ok('missed list r1,r2',p.get_by_test_id('reminder-list-missed').locator('[data-id]').evaluate_all('e=>e.map(x=>x.dataset.id)')==['r1','r2'])
    ok('upcoming list r3-5',p.get_by_test_id('reminder-list-upcoming').locator('[data-id]').evaluate_all('e=>e.map(x=>x.dataset.id)')==['r3','r4','r5'])
    ok('initial states',[st(p,i) for i in ['r1','r2','r3','r4','r5']]==['missed','missed','upcoming','upcoming','upcoming'])
    ok('every reminder has 3 actions',all(T(p,f'r{i}').get_by_test_id(t).count()==1 for i in range(1,6) for t in ['action-taken','action-snooze','action-skip']))
    ok('missed text says Missed',all('missed' in T(p,i).inner_text().lower() for i in ['r1','r2']))
    ok('upcoming never says Missed',all('missed' not in T(p,i).inner_text().lower() for i in ['r3','r4','r5']))
    ok('no undo/confirm/empty initially',p.get_by_test_id('undo').count()==0 and p.get_by_test_id('confirm-skip').count()==0 and p.get_by_test_id('empty-state').count()==0)
    ok('status initial',p.get_by_test_id('status').get_attribute('aria-live')=='polite' and 'missed' in p.get_by_test_id('status').inner_text())
    # take missed + undo
    T(p,'r1').get_by_test_id('action-taken').click()
    ok('r1 taken',st(p,'r1')=='taken');ok('r1 left missed list',p.get_by_test_id('reminder-list-missed').locator('[data-id=r1]').count()==0)
    ok('undo shown',p.get_by_test_id('undo').count()==1);ok('status taken','taken' in p.get_by_test_id('status').inner_text())
    ok('focus on undo',p.evaluate('document.activeElement.dataset.testid')=='undo')
    p.get_by_test_id('undo').click();ok('undo restores missed',st(p,'r1')=='missed' and p.get_by_test_id('reminder-list-missed').locator('[data-id=r1]').count()==1)
    ok('undo gone',p.get_by_test_id('undo').count()==0)
    # skip flow
    T(p,'r3').get_by_test_id('action-skip').click()
    ok('confirm shown, no state change',st(p,'r3')=='upcoming' and p.get_by_test_id('confirm-skip').count()==1 and p.get_by_test_id('cancel-skip').count()==1)
    p.get_by_test_id('cancel-skip').click();ok('cancel keeps',st(p,'r3')=='upcoming' and p.get_by_test_id('confirm-skip').count()==0)
    T(p,'r3').get_by_test_id('action-skip').click();p.keyboard.press('Escape');ok('Escape cancels',st(p,'r3')=='upcoming' and p.get_by_test_id('confirm-skip').count()==0)
    T(p,'r3').get_by_test_id('action-skip').click();p.get_by_test_id('confirm-skip').click()
    ok('skipped',st(p,'r3')=='skipped');ok('undo after skip',p.get_by_test_id('undo').count()==1)
    p.get_by_test_id('undo').click();ok('skip undone',st(p,'r3')=='upcoming')
    # snooze
    T(p,'r3').get_by_test_id('action-snooze').click();ok('r3 snoozed 15:15',st(p,'r3')=='snoozed' and '15:15' in p.get_by_test_id('status').inner_text())
    T(p,'r1').get_by_test_id('action-snooze').click();ok('r1 snoozed stays in missed list & says 14:15',st(p,'r1')=='snoozed' and p.get_by_test_id('reminder-list-missed').locator('[data-id=r1]').count()==1 and '14:15' in T(p,'r1').inner_text() and 'missed' in T(p,'r1').inner_text().lower())
    T(p,'r1').get_by_test_id('action-snooze').click();ok('snooze again 14:30','14:30' in T(p,'r1').inner_text())
    # take snoozed then undo restores snoozed
    T(p,'r1').get_by_test_id('action-taken').click();p.get_by_test_id('undo').click()
    ok('undo restores snoozed+time',st(p,'r1')=='snoozed' and '14:30' in T(p,'r1').inner_text())
    # resolve all
    for i in ['r1','r2','r3','r4']:T(p,i).get_by_test_id('action-taken').click()
    T(p,'r5').get_by_test_id('action-skip').click();ok('empty not yet',p.get_by_test_id('empty-state').count()==0)
    p.get_by_test_id('confirm-skip').click()
    ok('empty-state visible with text',p.get_by_test_id('empty-state').is_visible() and len(p.get_by_test_id('empty-state').inner_text())>10, p.get_by_test_id('empty-state').inner_text().replace('\n',' | '))
    ok('5 reminders still present',p.get_by_test_id('reminder').count()==5)
    p.get_by_test_id('undo').click();ok('empty gone after undo',p.get_by_test_id('empty-state').count()==0 and st(p,'r5')=='upcoming')
    # per-item restore out of order
    T(p,'r1').get_by_test_id('restore').click();ok('restore r1 out of order',st(p,'r1')=='snoozed' and st(p,'r2')=='taken')
    ok('no page errors',p.errs==[])
    # layout
    for w in (390,768,1440):
        q=fresh(w,900);q.set_viewport_size({'width':w,'height':900})
        sw=q.evaluate('[document.documentElement.scrollWidth,innerWidth]');ok(f'no horizontal overflow @{w}',sw[0]<=sw[1],str(sw))
        small=q.evaluate("[...document.querySelectorAll('button')].filter(b=>{const r=b.getBoundingClientRect();return r.width<44||r.height<44}).length");ok(f'buttons >=44px @{w}',small==0,str(small))
        T(q,'r2').get_by_test_id('action-skip').click()
        q.screenshot(path=f'{OUT}/own-tests/shot-{w}.png',full_page=True)
        if w==1440:
            xs=q.evaluate("[document.querySelector('[data-testid=reminder-list-missed]').getBoundingClientRect().x,document.querySelector('[data-testid=reminder-list-upcoming]').getBoundingClientRect().x]");ok('1440 two columns',xs[0]<xs[1]-300,str(xs))
    q=fresh(390,800,'dark');q.screenshot(path=f'{OUT}/own-tests/shot-390-dark.png',full_page=True)
    # keyboard-only
    k=fresh(390,800);k.keyboard.press('Tab');k.keyboard.press('Enter')
    ok('keyboard: Tab + Enter marks r1 taken (Taken is first tab stop)',st(k,'r1')=='taken')
    ok('external requests none',reqs==[],str(reqs))
    b.close()
bad=[n for n,c in res if not c];print('\nSUMMARY',len(res)-len(bad),'/',len(res),'passed; failed:',bad)
