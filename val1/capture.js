const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium}=require('playwright-core');
const axeSrc=fs.readFileSync(require.resolve('axe-core/axe.min.js'),'utf8');
const OUT=process.argv[2]; fs.mkdirSync(OUT,{recursive:true});
const man=JSON.parse(fs.readFileSync('manifest.json','utf8'));
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const probe=()=>{
  const de=document.documentElement, out={};
  out.h_overflow=de.scrollWidth>window.innerWidth+1; out.scrollWidth=de.scrollWidth; out.innerWidth=window.innerWidth; out.page_height=de.scrollHeight;
  let tiny=0,clip=0,small=0,texts=0;
  for(const el of document.querySelectorAll('body *')){
    const cs=getComputedStyle(el); if(cs.display==='none'||cs.visibility==='hidden')continue;
    const own=[...el.childNodes].some(n=>n.nodeType===3&&n.textContent.trim().length>0);
    if(own){texts++; if(parseFloat(cs.fontSize)<11)tiny++; if(cs.overflowX==='hidden'&&el.scrollWidth>el.clientWidth+1)clip++;}
    if(el.matches('a[href],button,input:not([type=hidden]),select,textarea,[role=button]')){const r=el.getBoundingClientRect(); if(r.width>0&&r.height>0&&(r.width<24||r.height<24))small++;}
  }
  out.tiny_text_nodes=tiny; out.clipped_text_elements=clip; out.small_targets=small; out.text_nodes=texts;
  const h1=document.querySelector('h1'); out.h1=h1?h1.textContent.trim().slice(0,120):null; out.h2_count=document.querySelectorAll('h2').length;
  const b=document.querySelector('button, a[role=button], input[type=submit]'); out.first_button=b?(b.textContent||b.value||'').trim().slice(0,80):null;
  out.title=document.title; return out;
};
(async()=>{
  const br=await chromium.launch({executablePath:'/usr/bin/google-chrome',args:['--host-resolver-rules=MAP * ~NOTFOUND']});
  const res={};
  for(const a of man.artifacts){
    const html=fs.readFileSync(a.path); res[a.id]={sha256:sha(html),path:a.path,set:a.set,bytes:html.length,views:{}};
    for(const w of [1280,390]){
      const ctx=await br.newContext({viewport:{width:w,height:900},deviceScaleFactor:1}); const p=await ctx.newPage();
      await p.goto('file://'+a.path,{waitUntil:'load'}); await p.waitForTimeout(600);
      const pr=await p.evaluate(probe);
      await p.evaluate(axeSrc); const ax=await p.evaluate(async()=>{const r=await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa']}});return r.violations.map(v=>({id:v.id,impact:v.impact,nodes:v.nodes.length}))});
      pr.axe=ax; pr.axe_color_contrast_nodes=(ax.find(v=>v.id==='color-contrast')||{nodes:0}).nodes;
      const tile=w===1280?1800:1600, maxT=w===1280?5:2, H=pr.page_height, files=[];
      for(let i=0,y=0;i<maxT&&y<H;i++,y+=tile){
        const f=`${a.id}_${w}_t${i+1}.png`; await p.screenshot({path:path.join(OUT,f),fullPage:true,clip:{x:0,y,width:w,height:Math.min(tile,H-y)}}); files.push(f);
      }
      pr.tiles=files; pr.tiles_total_needed=Math.ceil(H/tile); res[a.id].views[w]=pr; await ctx.close();
    }
  }
  fs.writeFileSync(path.join(OUT,'ground_truth_probe.json'),JSON.stringify(res,null,1)); await br.close();
})();
