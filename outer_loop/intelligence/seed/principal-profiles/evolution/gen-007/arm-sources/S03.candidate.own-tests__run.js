// Own checks for index.html. Run: node run.js  (serves ../ on 127.0.0.1 only)
const {chromium}=require('playwright'); const http=require('http'); const fs=require('fs'); const path=require('path');
const root=path.resolve(__dirname,'..'); let fails=0, passes=0;
const ok=(c,m)=>{ if(c){passes++;console.log('PASS',m)}else{fails++;console.log('FAIL',m)} };
const srv=http.createServer((q,s)=>{ if(q.url.split('?')[0]!=='/'&&q.url!=='/index.html'){s.writeHead(404);return s.end()} s.writeHead(200,{'content-type':'text/html'}); s.end(fs.readFileSync(path.join(root,'index.html'))); });
const T=(id)=>`[data-testid="${id}"]`, R=(id,t)=>`li[data-id="${id}"] ${T(t)}`;
async function tabTo(page,sel,max=60){ for(let i=0;i<=max;i++){ if(await page.evaluate(s=>{const a=document.activeElement;return !!a&&a.matches(s)},sel)) return i; await page.keyboard.press('Tab'); } return -1; }
const st=(page,id)=>page.getAttribute(`li[data-id="${id}"]`,'data-state');
const lum=h=>{if(h.length===4)h="#"+h[1]+h[1]+h[2]+h[2]+h[3]+h[3];const c=[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)/255).map(v=>v<=.03928?v/12.92:((v+.055)/1.055)**2.4);return .2126*c[0]+.7152*c[1]+.0722*c[2]};
const cr=(a,b)=>{const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)};
(async()=>{
  await new Promise(r=>srv.listen(0,'127.0.0.1',r)); const url=`http://127.0.0.1:${srv.address().port}/`;
  const browser=await chromium.launch();
  // --- contrast of design tokens
  const css=fs.readFileSync(path.join(root,'index.html'),'utf8'); const blocks=[...css.matchAll(/:root\{([^}]*)\}/g)].map(m=>Object.fromEntries([...m[1].matchAll(/--([\w-]+):(#[0-9a-fA-F]{3,6})/g)].map(x=>[x[1],x[2]])));
  const pairs=[['text','bg'],['text','surface'],['muted','surface'],['muted','bg'],['muted','miss-tint'],['muted','up-tint'],['muted','done-tint'],['text','miss-tint'],['miss-ink','miss'],['up-ink','up'],['done-ink','done'],['pri-ink','pri'],['danger','surface'],['focus','surface'],['miss','miss-tint'],['up','up-tint']];
  blocks.forEach((b,bi)=>pairs.forEach(([f,g])=>{const r=cr(b[f],b[g]);ok(r>=4.5,`contrast ${bi?'dark':'light'} ${f} on ${g} = ${r.toFixed(2)} (>=4.5)`)}));
  for(const w of [390,768,1440]){
    console.log('=== width',w);
    const ctx=await browser.newContext({viewport:{width:w,height:900}}); const page=await ctx.newPage();
    const ext=[]; page.on('request',q=>{ if(!q.url().startsWith('http://127.0.0.1')&&!q.url().startsWith('data:')) ext.push(q.url()) });
    const errs=[]; page.on('pageerror',e=>errs.push(e.message)); page.on('console',m=>{if(m.type()==='error')errs.push(m.text())});
    await page.goto(url);
    ok((await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)),`no horizontal scroll @${w}`);
    ok((await page.locator(`${T('reminder-list-missed')} ${T('reminder')}`).evaluateAll(e=>e.map(x=>x.dataset.id+':'+x.dataset.state).join()))==='r1:missed,r2:missed','missed list r1,r2');
    ok((await page.locator(`${T('reminder-list-upcoming')} ${T('reminder')}`).evaluateAll(e=>e.map(x=>x.dataset.id+':'+x.dataset.state).join()))==='r3:upcoming,r4:upcoming,r5:upcoming','upcoming list r3,r4,r5');
    ok(await page.locator(T('undo')).count()===0&&await page.locator(T('empty-state')).count()===0,'no undo / empty-state initially');
    ok(await page.locator(T('status')).getAttribute('role')==='status','status role');
    // mouse: take, undo
    await page.click(R('r1','action-taken'));
    ok(await st(page,'r1')==='taken','r1 taken'); ok(await page.locator(`${T('reminder-list-missed')} li[data-id=r1]`).count()===0,'r1 left missed list');
    ok(/r1|Metformin/.test(await page.textContent(T('status')))&&/taken/.test(await page.textContent(T('status'))),'status after take');
    ok(await page.locator(T('undo')).isVisible(),'undo visible after take');
    await page.click(T('undo')); ok(await st(page,'r1')==='missed','undo restores missed'); ok(await page.locator(T('undo')).count()===0,'undo gone after use');
    // skip: confirm, cancel, confirm
    await page.click(R('r3','action-skip'));
    ok(await st(page,'r3')==='upcoming'&&await page.locator(T('confirm-skip')).isVisible()&&await page.locator(T('cancel-skip')).isVisible(),'skip asks first, state unchanged');
    await page.click(T('cancel-skip')); ok(await st(page,'r3')==='upcoming'&&await page.locator(T('confirm-skip')).count()===0,'cancel leaves r3 upcoming');
    ok(await page.evaluate(()=>document.activeElement.matches('li[data-id=r3] [data-testid=action-skip]')),'focus back on Skip after cancel');
    await page.click(R('r3','action-skip')); await page.click(T('confirm-skip')); ok(await st(page,'r3')==='skipped','r3 skipped');
    await page.click(T('undo')); ok(await st(page,'r3')==='upcoming','undo skip -> upcoming');
    // snooze
    await page.click(R('r2','action-snooze')); ok(await st(page,'r2')==='snoozed'&&/14:15/.test(await page.textContent('li[data-id=r2]')),'r2 snoozed to 14:15');
    ok(await page.locator(`${T('reminder-list-missed')} li[data-id=r2]`).count()===1,'snoozed missed stays under Missed');
    await page.click(R('r3','action-snooze')); ok(/15:15/.test(await page.textContent('li[data-id=r3]')),'r3 snoozed to 15:15');
    await page.click(R('r3','action-snooze')); ok(/already snoozed/.test(await page.textContent(T('status'))),'second snooze explained, no change');
    // Put back from Done list (not last action)
    await page.click(R('r4','action-taken')); await page.click(R('r5','action-taken'));
    await page.locator(`li[data-id=r4] ${T('restore')}`).click(); ok(await st(page,'r4')==='upcoming','restore r4 from Done list');
    // empty state
    for(const id of ['r1','r2','r3','r4']) await page.click(R(id,'action-taken'));
    ok(await page.locator(T('empty-state')).isVisible()&&/Nothing left/.test(await page.textContent(T('empty-state'))),'empty-state visible with text');
    ok(/Nothing is left/.test(await page.textContent(T('status'))),'status announces empty');
    await page.click(T('undo')); ok(await page.locator(T('empty-state')).count()===0,'empty-state removed after undo');
    await page.screenshot({path:`shot-${w}-mixed.png`,fullPage:true});
    // --- keyboard only, fresh load
    await page.goto(url);
    await page.keyboard.press('Tab'); // first stop
    const n1=await tabTo(page,R('r1','action-taken')); ok(n1>=0,`kbd reach r1 Mark taken in ${n1} Tabs (first tab stop: ${await page.evaluate(()=>document.activeElement.textContent.slice(0,20))})`);
    await page.keyboard.press('Enter'); ok(await st(page,'r1')==='taken','kbd: Enter takes r1');
    ok(await page.evaluate(()=>document.activeElement.matches('[data-testid=undo]')),'kbd: focus moved to Undo'); ok(/marked taken/.test(await page.textContent(T('status'))),'kbd: status announced');
    await tabTo(page,R('r2','action-taken')); await page.keyboard.press('Space'); ok(await st(page,'r2')==='taken','kbd: Space takes r2');
    await tabTo(page,R('r3','action-snooze')); await page.keyboard.press('Enter'); ok(await st(page,'r3')==='snoozed','kbd: snooze r3');
    await tabTo(page,R('r4','action-skip')); await page.keyboard.press('Enter');
    ok(await page.evaluate(()=>document.activeElement.matches('[data-testid=confirm-skip]')),'kbd: focus moves to confirm-skip');
    await page.keyboard.press('Escape'); ok(await st(page,'r4')==='upcoming'&&await page.evaluate(()=>document.activeElement.matches('li[data-id=r4] [data-testid=action-skip]')),'kbd: Escape cancels, focus back on Skip');
    await page.keyboard.press('Enter'); await page.keyboard.press('Enter'); ok(await st(page,'r4')==='skipped','kbd: skip r4 confirmed with Enter');
    await tabTo(page,R('r5','action-taken')); await page.keyboard.press('Enter');
    await tabTo(page,R('r3','action-taken')); await page.keyboard.press('Enter');
    ok(await page.locator(T('empty-state')).isVisible(),'kbd: whole task completed, empty-state shown');
    await page.keyboard.press('Enter'); // focus is on Undo
    ok(await st(page,'r3')==='snoozed'&&await page.evaluate(()=>document.activeElement.matches('li[data-id=r3] h3')),'kbd: Undo via Enter restores r3 and focuses its heading');
    ok(await page.evaluate(()=>{const o=document.activeElement;const b=o.getBoundingClientRect();const bar=document.querySelector('.bar').getBoundingClientRect();return b.top>=bar.bottom-1}),'focused heading not hidden under sticky bar');
    await page.screenshot({path:`shot-${w}-kbd-end.png`,fullPage:false});
    ok(ext.length===0,'no external requests '+ext.join()); ok(errs.length===0,'no console/page errors '+errs.join());
    await ctx.close();
  }
  // initial screenshots
  for(const w of [390,768,1440]){ const c=await browser.newContext({viewport:{width:w,height:900}}); const p=await c.newPage(); await p.goto(url); await p.screenshot({path:`shot-${w}-initial.png`,fullPage:true}); await c.close(); }
  await browser.close(); srv.close(); console.log(`\n${passes} passed, ${fails} failed`); process.exit(fails?1:0);
})();
