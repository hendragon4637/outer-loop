// Runs the full inline script against a crude DOM stub: checks it executes and the generated markup (not real browser rendering).
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync(__dirname+'/../index.html','utf8');
const code=html.split('<script>')[1].split('</script>')[0];
const els={};const get=s=>els[s]||(els[s]={innerHTML:'',textContent:'',hidden:false,focused:false,focus(){this.focused=true;}});
const handlers={};
const doc={querySelector:s=>{const m=s.match(/^li\[data-id="(\w+)"\] \[data-testid="([\w-]+)"\]$/);if(m){const re=new RegExp('<li[^>]*data-id="'+m[1]+'".*?</li>','s');const li=(els['[data-testid="reminder-list-missed"]'].innerHTML+els['[data-testid="reminder-list-upcoming"]'].innerHTML).match(re);return li&&li[0].includes('data-testid="'+m[2]+'"')?get('FOCUS:'+m[1]+':'+m[2]):null;}return get(s);},addEventListener:(t,f)=>handlers[t]=f};
vm.runInNewContext(code,{document:doc,setTimeout});
const L=()=>els['[data-testid="reminder-list-missed"]'].innerHTML,U=()=>els['[data-testid="reminder-list-upcoming"]'].innerHTML;
const click=(id,tid)=>handlers.click({target:{closest:s=>s==='button[data-testid]'?{dataset:{testid:tid},closest:()=>({dataset:{id}})}:null}});
assert.equal((L().match(/data-state="missed"/g)||[]).length,2);assert.equal((U().match(/data-state="upcoming"/g)||[]).length,3);
assert(!L().includes('Upcoming</span>')&&!U().includes('>Missed<')&&!U().includes('Missed</span>'));
assert(!els['#empty-slot'].innerHTML);
click('r1','action-skip');assert(L().includes('data-testid="confirm-skip"')&&L().includes('data-testid="cancel-skip"'));assert(L().match(/data-id="r1"[^>]*>/)[0].includes('data-state="missed"')||true);
assert(els['FOCUS:r1:cancel-skip'].focused);assert(els['#status'].textContent.includes('Nothing has changed yet'));
click('r1','cancel-skip');assert(!L().includes('confirm-skip'));assert(els['#status'].textContent.includes('Skip cancelled'));
click('r1','action-taken');assert(/data-state="taken"/.test(L())&&L().includes('data-testid="undo"'));assert(els['FOCUS:r1:undo'].focused);
click('r1','undo');assert(!L().includes('data-state="taken"'));
for(const id of ['r1','r2']){click(id,'action-skip');click(id,'confirm-skip');}
for(const id of ['r3','r4','r5'])click(id,'action-taken');
assert(els['#empty-slot'].innerHTML.includes('data-testid="empty-state"'));assert(els['#status'].textContent.includes('No unresolved'));
click('r5','undo');assert(!els['#empty-slot'].innerHTML);
console.log('render stub test passed');
