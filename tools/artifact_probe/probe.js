// Deterministic offline layout probe (AQ-003, probe_version 0.1.0).
// Usage: node probe.js --manifest m.json --out DIR [--shots] [--widths 1280,390]
// manifest: {"artifacts":[{"id":"A","path":"/abs/file.html"}]}
// No network: all http(s) requests are aborted and recorded. Chrome path: $CHROME or /usr/bin/google-chrome.
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const { chromium } = require('playwright-core');
const PROBE_VERSION = '0.1.0';
const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i < 0 ? d : (process.argv[i + 1] && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : true); };
const MANIFEST = arg('manifest'), OUT = arg('out'), SHOTS = arg('shots', false) === true;
const WIDTHS = String(arg('widths', '1280,390')).split(',').map(Number);
if (!MANIFEST || !OUT) { console.error('need --manifest and --out'); process.exit(2); }
fs.mkdirSync(OUT, { recursive: true });
const axeSrc = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const sha = b => crypto.createHash('sha256').update(b).digest('hex');

// ---- runs inside the page ----
function inPage() {
  const de = document.documentElement, W = window.innerWidth;
  const vis = el => { const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const sel = el => { if (el.id) return el.tagName.toLowerCase() + '#' + el.id; const c = (el.getAttribute('class') || '').trim().split(/\s+/).filter(Boolean).slice(0, 2).join('.'); return el.tagName.toLowerCase() + (c ? '.' + c : ''); };
  const ownText = el => [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 0);
  const out = { viewport: { w: W, h: window.innerHeight }, document: { w: de.scrollWidth, h: de.scrollHeight } };
  const all = [...document.querySelectorAll('body *')].filter(vis);
  // scroll containers (user-scrollable overflow with hidden content)
  const scrollX = [], clipped = [], ellipsis = [];
  for (const el of all) {
    const cs = getComputedStyle(el);
    const wider = el.scrollWidth > el.clientWidth + 1, taller = el.scrollHeight > el.clientHeight + 1;
    if (['auto', 'scroll'].includes(cs.overflowX) && wider) scrollX.push({ el: sel(el), client: el.clientWidth, scroll: el.scrollWidth });
    else if (['hidden', 'clip'].includes(cs.overflowX) && wider && el.clientWidth > 0 && !['HTML', 'BODY'].includes(el.tagName)) {
      if (cs.textOverflow === 'ellipsis') ellipsis.push({ el: sel(el), text: el.textContent.trim().slice(0, 40) });
      else clipped.push({ el: sel(el), text: el.textContent.trim().slice(0, 40), client: el.clientWidth, scroll: el.scrollWidth });
    }
    if (['hidden', 'clip'].includes(cs.overflowY) && taller && ownText(el) && el.clientHeight > 0 && !['HTML', 'BODY'].includes(el.tagName) && !clipped.some(c => c.el === sel(el)))
      clipped.push({ el: sel(el), text: el.textContent.trim().slice(0, 40), axis: 'y', client: el.clientHeight, scroll: el.scrollHeight });
  }
  out.scroll_containers_x = scrollX.slice(0, 20);
  out.clipped_elements = clipped.slice(0, 20); out.clipped_count = clipped.length;
  out.ellipsis_truncated = ellipsis.slice(0, 10).length;
  // horizontal overflow of the document and its offenders (outside any scroll/clip container)
  out.h_overflow = de.scrollWidth > W + 1;
  const insideContainer = el => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if (o !== 'visible') return true; } return false; };
  out.h_overflow_offenders = out.h_overflow ? all.filter(el => el.getBoundingClientRect().right > W + 1 && !insideContainer(el)).slice(0, 8).map(sel) : [];
  // fonts
  let tiny = 0, small = 0, texts = 0, minFs = 999;
  for (const el of all) if (ownText(el)) { texts++; const fs = parseFloat(getComputedStyle(el).fontSize); if (fs < minFs) minFs = fs; if (fs < 11) tiny++; if (fs < 12) small++; }
  out.text_nodes = texts; out.min_font_px = texts ? minFs : null; out.tiny_text_nodes = tiny; out.small_text_nodes = small;
  // headings
  const hs = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(vis);
  out.headings = { h1: hs.filter(h => h.tagName === 'H1').length, h2: hs.filter(h => h.tagName === 'H2').length, h3: hs.filter(h => h.tagName === 'H3').length, outline: hs.slice(0, 30).map(h => h.tagName + ':' + h.textContent.trim().slice(0, 50)) };
  out.h1_text = (hs.find(h => h.tagName === 'H1') || {}).textContent ? hs.find(h => h.tagName === 'H1').textContent.trim().slice(0, 120) : null;
  out.title = document.title;
  // accessible names of buttons
  const name = el => { const lb = el.getAttribute('aria-labelledby'); if (lb) { const t = lb.split(/\s+/).map(i => (document.getElementById(i) || {}).textContent || '').join(' ').trim(); if (t) return t; }
    const al = el.getAttribute('aria-label'); if (al && al.trim()) return al.trim();
    const tx = (el.innerText || '').trim(); if (tx) return tx;
    const im = el.querySelector('img[alt]'); if (im && im.alt.trim()) return im.alt.trim();
    return (el.getAttribute('title') || el.value || '').trim(); };
  const btns = [...document.querySelectorAll('button,[role=button],input[type=submit],input[type=button]')].filter(vis);
  const firstDom = document.querySelector('button,[role=button],input[type=submit],input[type=button]');  // DOM order, even if hidden at this width
  out.buttons = { count: btns.length, unnamed: btns.filter(b => !name(b)).length, first_name: btns.length ? name(btns[0]) : null, first_name_dom: firstDom ? name(firstDom) : null, names: btns.slice(0, 15).map(name) };
  // small touch targets
  out.small_targets = [...document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,[role=button]')].filter(vis).filter(e => { const r = e.getBoundingClientRect(); return r.width < 24 || r.height < 24; }).length;
  // navigation
  const navs = [...document.querySelectorAll('nav,[role=navigation]')].filter(vis);
  out.nav = navs.slice(0, 4).map(n => ({ el: sel(n), links: [...n.querySelectorAll('a[href]')].filter(vis).length, overflows_x: n.scrollWidth > n.clientWidth + 1, wraps_lines: (() => { const ys = new Set([...n.querySelectorAll('a[href]')].filter(vis).map(a => Math.round(a.getBoundingClientRect().top))); return ys.size; })() }));
  out.nav_toggles = [...document.querySelectorAll('[aria-expanded]')].filter(vis).length;
  // default link styling: visible links whose colour is the UA default blue
  out.default_blue_links = [...document.querySelectorAll('a[href]')].filter(vis).filter(a => getComputedStyle(a).color === 'rgb(0, 0, 238)').length;
  return out;
}

(async () => {
  const man = JSON.parse(fs.readFileSync(MANIFEST, 'utf8'));
  const br = await chromium.launch({ executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: ['--host-resolver-rules=MAP * ~NOTFOUND'] });
  const res = { probe_version: PROBE_VERSION, node: process.version, artifacts: {} };
  for (const a of man.artifacts) {
    const html = fs.readFileSync(a.path);
    const rec = { sha256: sha(html), bytes: html.length, views: {} };
    for (const w of WIDTHS) {
      const ctx = await br.newContext({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1 });
      const p = await ctx.newPage(); const blocked = [];
      await p.route(u => /^https?:/.test(u.toString()), r => { blocked.push(r.request().url().slice(0, 120)); r.abort(); });
      await p.goto('file://' + a.path, { waitUntil: 'load' }); await p.waitForTimeout(400);
      const v = await p.evaluate(inPage);
      v.external_requests_blocked = blocked.slice(0, 10); v.external_requests_blocked_count = blocked.length;
      // page-level horizontal behaviour: can the user actually scroll sideways? (body/html overflow-x:hidden hides content instead)
      v.page_scroll = await p.evaluate(() => { window.scrollTo(2000, 0); const x = window.scrollX; window.scrollTo(0, 0); return { doc_w: document.documentElement.scrollWidth, inner: window.innerWidth, scrolled_x: x }; });
      v.page_clip = v.page_scroll.doc_w > v.page_scroll.inner + 1 && v.page_scroll.scrolled_x === 0;
      if (v.page_clip) v.h_overflow = false;           // not a scrollable overflow: content is cut off
      v.clipped_total = v.clipped_count + (v.page_clip ? 1 : 0);
      await p.evaluate(axeSrc);
      v.axe = await p.evaluate(async () => (await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa'] } })).violations.map(x => ({ id: x.id, impact: x.impact, nodes: x.nodes.length })));
      v.contrast_nodes = (v.axe.find(x => x.id === 'color-contrast') || { nodes: 0 }).nodes;
      // interaction evidence: scroll each horizontal scroll container to its end and confirm hidden content becomes reachable
      v.interactions = [];
      for (const sc of v.scroll_containers_x.slice(0, 5)) {
        const r = await p.evaluate(s => { const els = [...document.querySelectorAll('*')].filter(e => { const cs = getComputedStyle(e); return ['auto', 'scroll'].includes(cs.overflowX) && e.scrollWidth > e.clientWidth + 1; });
          const e = els.find(x => (x.id ? x.tagName.toLowerCase() + '#' + x.id : '') === s.el) || els.find(x => x.tagName.toLowerCase() === s.el.split(/[.#]/)[0]);
          if (!e) return { found: false }; e.scrollLeft = 0; const before = e.scrollLeft; e.scrollLeft = e.scrollWidth; const after = e.scrollLeft; const reached = after + e.clientWidth >= e.scrollWidth - 1; e.scrollLeft = 0; return { found: true, before, after, reaches_end: reached }; }, sc);
        v.interactions.push({ kind: 'scroll_container', target: sc.el, ...r, confirmed_scrollable: !!(r.found && r.after > r.before && r.reaches_end) });
      }
      // responsive nav toggle, if the page declares one
      if (v.nav_toggles > 0) {
        const r = await p.evaluate(() => { const t = [...document.querySelectorAll('[aria-expanded]')].find(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }); if (!t) return null; const before = t.getAttribute('aria-expanded'); t.click(); return { before, after: t.getAttribute('aria-expanded') }; });
        if (r) v.interactions.push({ kind: 'nav_toggle', ...r, confirmed_toggle: r.before !== r.after });
      }
      if (SHOTS) {
        const tile = w >= 1000 ? 1800 : 1600, H = v.document.h, files = [];
        for (let i = 0, y = 0; y < H && i < 6; i++, y += tile) { const f = `${a.id}_${w}_t${i + 1}.png`; await p.screenshot({ path: path.join(OUT, f), fullPage: true, clip: { x: 0, y, width: w, height: Math.min(tile, H - y) } }); files.push(f); }
        v.tiles = files; v.tiles_total_needed = Math.ceil(H / tile);
      }
      rec.views[w] = v; await ctx.close();
    }
    res.artifacts[a.id] = rec;
  }
  fs.writeFileSync(path.join(OUT, 'probe.json'), JSON.stringify(res, null, 1)); await br.close();
})().catch(e => { console.error(e); process.exit(1); });
