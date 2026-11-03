// Extracts the pure LOGIC block from ../index.html and asserts on it. Run: node logic.test.js
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const h=fs.readFileSync(__dirname+'/../index.html','utf8');
const src=h.split('/* LOGIC-START')[1].split('/* LOGIC-END */')[0].replace(/^[^\n]*\n/,'');
const c={};vm.createContext(c);vm.runInContext(src+';this.x={match,sum,appliedText,compareParts,changeMessage,emptyText,DEFAULTS,DATA}',c);
const L=c.x,S=(region,period,compare=false)=>({region,period,compare});
const n=(s)=>L.match(s).length;
assert.equal(n(L.DEFAULTS),3);                       // All regions + Last 30 days
assert.equal(L.sum(L.match(L.DEFAULTS)),1120);       // 510+340+270
assert.equal(n(S('East','Last 7 days')),0);          // the empty case
assert.equal(n(S('All regions','Last 7 days')),2);
assert.equal(n(S('North','This quarter')),1);
assert.equal(L.DATA.length,8);
assert.match(L.appliedText(S('North','Last 7 days',true)),/North.*Last 7 days.*on/);
const cp=L.compareParts(S('South','This quarter',true));
assert.match(cp.main,/South/);assert.match(cp.main,/This quarter/);assert.match(cp.main,/previous quarter/);
// changing region must not mention changing period/compare, and must say they are unchanged
const m=L.changeMessage('region',S('All regions','Last 30 days',true),S('East','Last 30 days',true));
assert.match(m,/Region changed from All regions to East/);assert.match(m,/unchanged/);assert.match(m,/compare \(on\)/);
assert.match(L.changeMessage('period',S('East','Last 30 days'),S('East','Last 7 days')),/No rows match/);
assert.match(L.changeMessage('reset',S('East','Last 7 days',true),L.DEFAULTS),/region East to All regions.*period Last 7 days to Last 30 days.*compare on to off/);
assert.match(L.changeMessage('reset',L.DEFAULTS,L.DEFAULTS),/already at defaults/);
console.log('all logic assertions passed');
