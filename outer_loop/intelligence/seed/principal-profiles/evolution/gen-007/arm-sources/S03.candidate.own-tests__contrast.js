// WCAG contrast for the badge/text pairs defined in :root tokens (light and dark blocks).
const h=require('fs').readFileSync(__dirname+'/../index.html','utf8');
const css=h.split('<style>')[1].split('</style>')[0];
const blocks=[css.split(':root{')[1].split('}')[0],css.split('prefers-color-scheme:dark){')[1].split('}')[0]];
const lum=x=>{const c=[1,3,5].map(i=>parseInt(x.slice(i,i+2),16)/255).map(v=>v<=.03928?v/12.92:((v+.055)/1.055)**2.4);return .2126*c[0]+.7152*c[1]+.0722*c[2]};
const cr=(a,b)=>{const[x,y]=[lum(a),lum(b)].sort((p,q)=>q-p);return (x+.05)/(y+.05)};
['light','dark'].forEach((n,k)=>{const v={};[...blocks[k].matchAll(/--([\w-]+):(#[0-9a-f]{6})/gi)].forEach(m=>v[m[1]]=m[2]);
 const pairs=[['text','bg'],['text','surface'],['muted','bg'],['muted','surface'],['text','miss-bg'],['muted','miss-bg'],['text','up-bg'],['muted','up-bg'],['text','ok-bg'],['text','skip-bg'],['text','snz-bg'],['miss-on','miss'],['up-on','up'],['ok-on','ok'],['skip-on','skip'],['snz-on','snz'],['focus','bg'],['focus','surface'],['miss','surface'],['up','surface']];
 pairs.forEach(([a,b])=>{const r=cr(v[a],v[b]);console.log(n,a+' on '+b,r.toFixed(2),r>=4.5?'ok':(r>=3?'ok-nontext(3:1)':'FAIL'));});});
