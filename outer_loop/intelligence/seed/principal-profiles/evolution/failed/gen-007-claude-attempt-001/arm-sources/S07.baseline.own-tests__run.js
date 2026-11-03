// Own checks. Serves ../ over a local http server, drives index.html with Playwright (chromium).
const http=require('http'),fs=require('fs'),path=require('path');
const {chromium}=require('playwright');
const root=path.join(__dirname,'..');
const srv=http.createServer((q,r)=>{if(q.url.split('?')[0]!=='/'){r.writeHead(404);return r.end()}r.writeHead(200,{'content-type':'text/html'});r.end(fs.readFileSync(path.join(root,'index.html')))});
let pass=0,fail=0;const ok=(c,m)=>{c?pass++:fail++;console.log((c?'PASS ':'FAIL ')+m)};
const T=id=>`[data-testid="${id}"]`;
(async()=>{
await new Promise(r=>srv.listen(0,'127.0.0.1',r));const url='http://127.0.0.1:'+srv.address().port+'/';
const b=await chromium.launch();
const reqs=[];
for(const w of [390,768,1440]){
 const p=await b.newPage({viewport:{width:w,height:900}});
 p.on('request',r=>{if(!r.url().startsWith(url))reqs.push(r.url())});
 const errs=[];p.on('pageerror',e=>errs.push(String(e)));
 await p.goto(url);
 ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`${w}px: no horizontal scroll`);
 ok(await p.locator(T('error-summary')).count()===0,`${w}px: no summary before submit`);
 if(w===390||w===1440)await p.screenshot({path:`shot-initial-${w}.png`,fullPage:true});
 // empty submit
 await p.click(T('submit'));
 ok(await p.locator(T('error-summary')).isVisible(),`${w}px: summary visible after empty submit`);
 ok(await p.locator(T('error-summary')+' a').count()===4,`${w}px: 4 summary links`);
 for(const f of['fullname','dob','postcode','consent'])ok(await p.locator(T('error-'+f)).count()===1,`${w}px: error-${f} present`);
 ok(await p.evaluate(()=>document.activeElement.getAttribute('data-testid'))==='error-summary',`${w}px: focus on summary`);
 ok((await p.locator(T('status')).innerText()).includes('4 problems'),`${w}px: status says 4 problems`);
 ok(await p.locator(T('field-dob')).getAttribute('aria-invalid')==='true',`${w}px: aria-invalid set`);
 if(w===390||w===1440)await p.screenshot({path:`shot-errors-${w}.png`,fullPage:true});
 // link focuses field
 await p.locator(T('error-summary')+' a').nth(1).click();
 ok(await p.evaluate(()=>document.activeElement.getAttribute('data-testid'))==='field-dob',`${w}px: summary link focuses dob`);
 await p.reload();
 // values kept + each dob case
 const cases=[['31/02/2000','does not exist'],['1990-05-03','DD/MM/YYYY'],['abc','DD/MM/YYYY'],['01/01/2999','past'],['5/3/1990','DD/MM/YYYY'],['15/13/1990','does not exist'],['01/01/1850','1900']];
 await p.fill(T('field-fullname'),'Ana Lima');await p.fill(T('field-postcode'),'1234');
 for(const [v,s] of cases){await p.fill(T('field-dob'),v);await p.click(T('submit'));
  const t=await p.locator(T('error-dob')).innerText();ok(t.includes(s),`${w}px: dob "${v}" -> "${t.replace(/\n/g,' ')}"`)}
 ok(await p.inputValue(T('field-fullname'))==='Ana Lima'&&await p.inputValue(T('field-postcode'))==='1234',`${w}px: typed values kept`);
 ok(await p.locator(T('error-fullname')).count()===0,`${w}px: no error-fullname when valid`);
 ok(await p.locator(T('error-postcode')).count()===1,`${w}px: postcode 1234 invalid`);
 // fix-as-you-go
 await p.fill(T('field-dob'),'27/03/1985');
 ok(await p.locator(T('error-dob')).count()===0,`${w}px: dob error clears on valid input`);
 await p.fill(T('field-postcode'),'12345');await p.check(T('field-consent'));
 ok(await p.locator(T('error-summary')).count()===0,`${w}px: summary gone when all fixed`);
 await p.click(T('submit'));
 const s=await p.locator(T('success')).innerText();
 ok(/[A-Za-z0-9-]{6,}/.test(s)&&/CP-[A-Z2-9]{4}-[A-Z2-9]{4}/.test(s),`${w}px: success with reference`);
 ok((await p.locator(T('status')).innerText()).includes('Application received'),`${w}px: status on success`);
 if(w===390||w===1440)await p.screenshot({path:`shot-success-${w}.png`,fullPage:true});
 // postcode variants & whitespace name
 await p.reload();
 for(const [v,bad] of [['12345',0],['1234',1],['123456',1],['12 345',1],['abcde',1],[' 12345 ',0]]){
  await p.fill(T('field-fullname'),'  ');await p.fill(T('field-postcode'),v);await p.click(T('submit'));
  ok((await p.locator(T('error-postcode')).count())===bad,`${w}px: postcode "${v}" ${bad?'invalid':'valid'}`)}
 ok(await p.locator(T('error-fullname')).count()===1,`${w}px: blank-space name invalid`);
 // keyboard-only: tab order and submit with Enter
 await p.reload();await p.keyboard.press('Tab');
 ok(await p.evaluate(()=>document.activeElement.id)==='fullname',`${w}px: first Tab -> full name`);
 await p.keyboard.type('Ana Lima');await p.keyboard.press('Tab');await p.keyboard.type('27/03/1985');await p.keyboard.press('Tab');await p.keyboard.type('12345');await p.keyboard.press('Tab');await p.keyboard.press('Space');await p.keyboard.press('Tab');await p.keyboard.press('Enter');
 ok(await p.locator(T('success')).isVisible(),`${w}px: keyboard-only full submission works`);
 ok(errs.length===0,`${w}px: no page errors ${errs.join(';')}`);
 await p.close();
}
ok(reqs.length===0,'no external requests: '+reqs.join(','));
// accessibility tree sample on 390
const p=await b.newPage({viewport:{width:390,height:900}});await p.goto(url);await p.click(T('submit'));
fs.writeFileSync('aria-snapshot-after-failed-submit.txt',await p.locator('main').ariaSnapshot());
await b.close();srv.close();
console.log(`\n${pass} passed, ${fail} failed`);process.exit(fail?1:0);
})().catch(e=>{console.error(e);process.exit(2)});
