# Own checks: Playwright (python, chromium headless) against a local static server of ../index.html.
import sys, threading, http.server, socketserver, os, json
from playwright.sync_api import sync_playwright
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
srv = socketserver.TCPServer(('127.0.0.1',0), Q); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL=f'http://127.0.0.1:{port}/index.html'
res=[]; ext=[]
def chk(name, cond, detail=''):
    res.append((name, bool(cond), detail)); print(('PASS' if cond else 'FAIL'), name, detail)
def T(p,i): return p.locator(f'[data-testid="{i}"]')
def state(p): return (T(p,'filter-region').input_value(), T(p,'filter-period').input_value(), T(p,'compare-toggle').is_checked())
def rows(p): return T(p,'results-table').locator('tr').all_inner_texts()
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for w in (390,768,1440):
        pg = b.new_page(viewport={'width':w,'height':900})
        pg.on('request', lambda r: ext.append(r.url) if not r.url.startswith(f'http://127.0.0.1:{port}') else None)
        errs=[]; pg.on('pageerror', lambda e: errs.append(str(e))); pg.on('console', lambda m: errs.append(m.text) if m.type=='error' else None)
        pg.goto(URL)
        tag=f'[{w}px] '
        chk(tag+'defaults', state(pg)==('All regions','Last 30 days',False), str(state(pg)))
        chk(tag+'default rows = 3', len(rows(pg))==3, str(rows(pg)))
        chk(tag+'comparison label hidden when compare off', not T(pg,'comparison-label').is_visible())
        chk(tag+'empty hidden by default', not T(pg,'empty-state').is_visible())
        chk(tag+'no horizontal scroll', pg.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth'))
        # keyboard-only primary task: Tab to region, choose East via keys, tab to period, choose Last 7 days -> empty; toggle compare with Space; reset with Enter
        pg.keyboard.press('Tab'); pg.keyboard.press('Tab')  # skip link, then region
        chk(tag+'Tab order reaches region select', pg.evaluate("document.activeElement.dataset.testid")=='filter-region')
        pg.keyboard.type('East')  # native select type-ahead (changes + fires change in chromium)
        chk(tag+'region East by keyboard', state(pg)[0]=='East' and state(pg)[1]=='Last 30 days', str(state(pg)))
        chk(tag+'East/30d rows', rows(pg)==['East\tLast 30 days\t270'] or len(rows(pg))==1, str(rows(pg)))
        pg.keyboard.press('Tab'); pg.keyboard.type('Last 7')
        chk(tag+'period Last 7 days by keyboard; region unchanged', state(pg)==('East','Last 7 days',False), str(state(pg)))
        chk(tag+'East+7d no rows & empty state shown with text', len(rows(pg))==0 and T(pg,'empty-state').is_visible() and len(T(pg,'empty-state').inner_text())>20, T(pg,'empty-state').inner_text())
        chk(tag+'status explains empty', 'No rows match East and Last 7 days' in T(pg,'status').inner_text(), T(pg,'status').inner_text())
        pg.keyboard.press('Tab'); pg.keyboard.press('Space')
        chk(tag+'compare on by Space; region/period unchanged', state(pg)==('East','Last 7 days',True), str(state(pg)))
        lab=T(pg,'comparison-label')
        chk(tag+'label visible & names region, period and previous', lab.is_visible() and all(x in lab.inner_text() for x in ('East','Last 7 days','previous period','7 days before')), lab.inner_text())
        chk(tag+'applied summary', T(pg,'applied-filters').inner_text()=='Region: East · Period: Last 7 days · Compare to previous period: on', T(pg,'applied-filters').inner_text())
        # empty-state action: Tab to reset? first Tab goes to reset button; go Shift+Tab not needed. Use suggestion button
        pg.locator('#empty-actions button').first.click()
        chk(tag+'suggestion changes only period, focus moves to period select', state(pg)==('East','Last 30 days',True) and pg.evaluate("document.activeElement.dataset.testid")=='filter-period', str(state(pg)))
        chk(tag+'label updates to new period', 'Last 30 days' in lab.inner_text() and 'Last 7 days' not in lab.inner_text(), lab.inner_text())
        # reset by keyboard
        pg.focus('[data-testid="reset-filters"]'); pg.keyboard.press('Enter')
        st=T(pg,'status').inner_text()
        chk(tag+'reset restores defaults', state(pg)==('All regions','Last 30 days',False), str(state(pg)))
        chk(tag+'reset status lists exactly what changed', 'Region East to All regions' in st and 'Compare on to off' in st and 'Period' not in st.split('Changed:')[1].split('.')[0], st)
        chk(tag+'undo offered, label hidden', T(pg,'undo-reset').is_visible() and not lab.is_visible())
        pg.keyboard.press('Tab'); pg.keyboard.press('Enter')
        chk(tag+'undo restores prior filters; focus on reset', state(pg)==('East','Last 30 days',True) and pg.evaluate("document.activeElement.dataset.testid")=='reset-filters', str(state(pg)))
        # reset at defaults is reported, not silent
        pg.focus('[data-testid="reset-filters"]'); pg.keyboard.press('Enter'); pg.keyboard.press('Enter')
        chk(tag+'reset when already default reports no-op', 'already at their defaults' in T(pg,'status').inner_text(), T(pg,'status').inner_text())
        # independence: change each filter, other two untouched, for every combination
        bad=[]
        for r in ['All regions','North','South','East']:
            for p_ in ['Last 7 days','Last 30 days','This quarter']:
                for c in (False,True):
                    T(pg,'filter-region').select_option(r); T(pg,'filter-period').select_option(p_)
                    if T(pg,'compare-toggle').is_checked()!=c: T(pg,'compare-toggle').click()
                    exp=[ (x['region'],x['period'],x['revenue']) for x in []]
                    got=[tuple(t.split('\t')) for t in rows(pg)]
                    D=[('North','Last 7 days',120),('North','Last 30 days',510),('North','This quarter',1400),('South','Last 7 days',80),('South','Last 30 days',340),('South','This quarter',990),('East','Last 30 days',270),('East','This quarter',760)]
                    want=[(a,b_,str(v)) for a,b_,v in D if (r=='All regions' or a==r) and b_==p_]
                    if got!=want or state(pg)!=(r,p_,c) or T(pg,'comparison-label').is_visible()!=c: bad.append((r,p_,c,got))
        chk(tag+'all 24 combinations: rows correct, no cross-filter change, label iff compare', not bad, str(bad[:2]))
        chk(tag+'no page errors', not errs, str(errs))
        pg.screenshot(path=f'own-tests/shot-{w}.png', full_page=True)
        pg.close()
    b.close()
chk('no external requests', not ext, str(ext))
print(json.dumps({'passed':sum(1 for r in res if r[1]),'total':len(res)}))
sys.exit(0 if all(r[1] for r in res) else 1)
