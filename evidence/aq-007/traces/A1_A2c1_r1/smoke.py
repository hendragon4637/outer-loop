from playwright.sync_api import sync_playwright
URL='file:///tmp/aq007x/run/A1_A2c1_r1/index.html'
def lum(c):
    r=[x/255 for x in c]; r=[x/12.92 if x<=.03928 else ((x+.055)/1.055)**2.4 for x in r]
    return .2126*r[0]+.7152*r[1]+.0722*r[2]
def parse(s):
    import re; n=[float(x) for x in re.findall(r'[\d.]+',s)][:3]; return n
CHK="""()=>{const out=[];for(const e of document.querySelectorAll('a,button,input,select,textarea,summary,[role=button],[tabindex]')){const r=e.getBoundingClientRect();if(!r.width&&!r.height)continue;const cs=getComputedStyle(e);if(r.width<44||r.height<44)out.push(['SIZE',e.id||e.tagName,r.width,r.height]);if(parseFloat(cs.fontSize)<14)out.push(['FONT',e.id,cs.fontSize]);}
const tx=[];for(const e of document.querySelectorAll('p,label,legend,button,h1,h2,input')){const r=e.getBoundingClientRect();if(!r.width)continue;let b=e,bg;while(b){bg=getComputedStyle(b).backgroundColor;if(!/rgba\\(0, 0, 0, 0\\)|transparent/.test(bg))break;b=b.parentElement}tx.push([e.id||e.tagName,getComputedStyle(e).color,bg||'rgb(255,255,255)'])}
return [out,tx,document.documentElement.scrollWidth,innerWidth]}"""
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for scheme in ['light','dark']:
        ctx=b.new_context(viewport={'width':390,'height':844},color_scheme=scheme)
        pg=ctx.new_page(); pg.goto(URL)
        def check(tag):
            out,tx,sw,iw=pg.evaluate(CHK)
            print(scheme,tag,'issues',out,'scroll',sw,iw)
            for n,c,bg in tx:
                a,bb=lum(parse(c)),lum(parse(bg)); cr=(max(a,bb)+.05)/(min(a,bb)+.05)
                if cr<4.5: print('  LOWCONTRAST',n,c,bg,round(cr,2))
        check('s1')
        pg.click('#next'); 
        print(' errs',[pg.inner_text(i) for i in ['#e-name','#e-addr','#e-zip']],'focus',pg.evaluate('document.activeElement.id'))
        pg.screenshot(path=f'shots/s1err_{scheme}.png')
        pg.fill('#name','Ann'); pg.fill('#addr','1 Main'); pg.fill('#zip',' 12345 ')
        pg.click('#next'); print(' step',pg.inner_text('#progress'),pg.evaluate('document.activeElement.id'))
        pg.reload(); print(' reload step',pg.inner_text('#progress'),pg.input_value('#name'))
        pg.click('#place'); print(' pm err',pg.inner_text('#e-pm'))
        pg.click('#pm-card'); pg.type('#card','4111111111111111'); print(' card',pg.input_value('#card'))
        pg.fill('#card','41'); pg.click('#place'); print(' ',pg.inner_text('#e-card'))
        pg.fill('#card','4111 1111 1111 1234'); pg.click('#place'); print(' ',pg.inner_text('#notice'),pg.is_visible('#retry'))
        check('s2'); pg.screenshot(path=f'shots/s2fail_{scheme}.png')
        pg.click('#back'); print(' back',pg.inner_text('#progress'),pg.input_value('#addr'))
        pg.click('#next'); pg.click('#pm-inv'); pg.click('#retry')
        print(' done',pg.inner_text('#done'))
        pg.screenshot(path=f'shots/done_{scheme}.png')
        pg.reload(); print(' after reload',pg.inner_text('#progress'),repr(pg.input_value('#name')))
        ctx.close()
    for w in (320,390,1280):
        pg=b.new_page(viewport={'width':w,'height':800}); pg.goto(URL)
        print(w,pg.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    b.close()
