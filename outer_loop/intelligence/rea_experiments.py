"""REA v1 ingestion and read-only static views; no agent execution or promotion."""
from __future__ import annotations
import argparse
import hashlib
import html
import json
import math
import os
import re
import sqlite3
import struct
import stat
import time
from pathlib import Path
from datetime import datetime, timezone
from jsonschema import Draft202012Validator, FormatChecker
from .principal_dashboard_publish import _atomic, _swap_current, _status, mark_stale, leak_scan, _clean

SCHEMAS = Path(__file__).with_name('schemas')
REPORT_SHA = '216a779e901c870fbc80213d88d3d20fc003bf488d60645dbcf0dbe5f8461a86'
EVENT_SHA = '9440cf4a7d928df845278bbab2d03824606f50b7073813fe5ba4fc9a4ed7dfe5'
MAX_JSON = 4 * 1024 * 1024
MAX_MEDIA = 8 * 1024 * 1024

def digest(data): return hashlib.sha256(data).hexdigest()
def canonical(doc): return json.dumps(doc, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
def moment(value):return datetime.fromisoformat(value.replace('Z','+00:00'))
def loads(raw):
    if len(raw) > MAX_JSON: raise ValueError('JSON exceeds bounded import policy')
    def pairs(items):
        d = {}
        for k,v in items:
            if k in d: raise ValueError('duplicate JSON key')
            d[k] = v
        return d
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))

def validate(doc, kind='report'):
    p = SCHEMAS / f'rea-experiment-{kind}.schema.json'
    raw = p.read_bytes()
    if digest(raw) != (REPORT_SHA if kind == 'report' else EVENT_SHA): raise ValueError('frozen schema integrity mismatch')
    Draft202012Validator(loads(raw), format_checker=FormatChecker()).validate(doc)
    if kind == 'event':
        if digest(canonical(doc['payload'])) != doc['payload_sha256']: raise ValueError('event payload hash mismatch')
        return
    if doc['provenance']['schema_sha256'] != REPORT_SHA: raise ValueError('producer schema mismatch')
    if moment(doc['updated_at']) < moment(doc['created_at']): raise ValueError('report clock order')
    ids=set(); indexes=set()
    for it in doc['iterations']:
        if it['iteration_id'] in ids or it['index'] in indexes: raise ValueError('duplicate iteration identity')
        ids.add(it['iteration_id']); indexes.add(it['index'])
        if moment(it['ended_at']) < moment(it['started_at']): raise ValueError('iteration clock order')
        mids=set()
        for metric in it['metrics']:
            if metric['metric_id'] in mids: raise ValueError('duplicate metric in iteration')
            mids.add(metric['metric_id'])
            if metric['status'] in ('missing','invalid','not_applicable') and ('value' not in metric or metric['value'] is not None): raise ValueError('missing metrics require explicit null')
            if metric['status']=='measured' and not metric.get('tool_version'): raise ValueError('measured metric requires method version')
            for ref in metric['evidence_refs']:
                if ref not in doc['evidence']: raise ValueError('unknown metric evidence')
                if metric['status']=='measured' and doc['evidence'][ref]['verification']!='verified': raise ValueError('measured evidence not verified')
        for ref in it['evidence_refs']:
            if ref not in doc['evidence']: raise ValueError('unknown iteration evidence')
    for inv in doc['execution']['rea_invocations']:
        if inv['output_evidence_id'] not in doc['evidence']: raise ValueError('REA invocation output absent')

def safe_file(root, relative, limit=MAX_MEDIA):
    root=Path(root).resolve(strict=True)
    p=Path(relative)
    if p.is_absolute() or '..' in p.parts or not p.parts: raise ValueError('unsafe evidence path')
    current=root
    for part in p.parts:
        current=current/part
        if current.is_symlink(): raise ValueError('symlink evidence forbidden')
    current.resolve(strict=True).relative_to(root)
    if not current.is_file() or current.stat().st_size>limit: raise ValueError('evidence size/type policy')
    return current

def media_suffix(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        if len(data)<24 or data[12:16]!=b'IHDR': raise ValueError('invalid PNG')
        w,h=struct.unpack('>II',data[16:24])
        if not w or not h or w*h>50000000: raise ValueError('image dimensions outside policy')
        return '.png'
    if data.startswith(b'\xff\xd8\xff'): return '.jpg'
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP': return '.webp'
    if data[4:8]==b'ftyp': return '.mp4'
    if data.startswith(b'\x1aE\xdf\xa3'): return '.webm'
    raise ValueError('unsupported evidence media; HTML/SVG never executed')

def read_evidence(root,relative,limit=MAX_MEDIA):
    """Directory-fd walk closes symlink/ancestor races on producer-owned paths."""
    safe_file(root,relative,limit)
    fd=os.open(Path(root).resolve(),os.O_RDONLY|os.O_DIRECTORY)
    try:
        parts=Path(relative).parts
        for part in parts[:-1]:
            new=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=new
        filefd=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            info=os.fstat(filefd)
            if not stat.S_ISREG(info.st_mode) or info.st_size>limit:raise ValueError('evidence size/type policy')
            chunks=[];remaining=limit+1
            while remaining:
                b=os.read(filefd,min(remaining,65536))
                if not b:break
                chunks.append(b);remaining-=len(b)
            data=b''.join(chunks)
            if len(data)>limit:raise ValueError('evidence grew past limit')
            return data
        finally:os.close(filefd)
    finally:os.close(fd)

class Store:
    """SQLite journal/index + immutable original bytes, matching existing factory stores."""
    def __init__(self, root, raib_root=None):
        self.root=Path(root)
        if self.root.is_symlink():raise ValueError('store root must not be a symlink')
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True); self.blobs=self.root/'blobs'; self.blobs.mkdir(mode=0o700,exist_ok=True)
        self.raib_root=Path(raib_root).resolve() if raib_root else None
        self.db=self.root/'rea.sqlite3'
        with self.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY,experiment TEXT,run TEXT,hash TEXT UNIQUE,mode TEXT,report TEXT,assets TEXT,source TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS events(event_id TEXT PRIMARY KEY,run TEXT,sequence INTEGER,hash TEXT,payload TEXT,raw_hash TEXT,UNIQUE(run,sequence));
            CREATE TABLE IF NOT EXISTS receipts(id INTEGER PRIMARY KEY,source TEXT,raw_hash TEXT,canonical_hash TEXT,state TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY,source TEXT,hash TEXT,payload TEXT,state TEXT,UNIQUE(source,hash));
            CREATE TABLE IF NOT EXISTS quarantine(id INTEGER PRIMARY KEY,source TEXT,hash TEXT,reason TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY,source TEXT,hash TEXT,summary TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);''')
    def connect(self): return sqlite3.connect(self.db,timeout=20)
    def blob(self, raw):
        h=digest(raw); p=self.blobs/h
        try:
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o400)
        except FileExistsError:
            if digest(p.read_bytes())!=h: raise ValueError('immutable blob corrupt')
        else:
            with os.fdopen(fd,'wb') as f: f.write(raw);f.flush();os.fsync(f.fileno())
        return h
    def quarantine(self,source,raw,reason):
        h=self.blob(raw)
        with self.connect() as c:
            detail=str(reason)[:1000]
            c.execute('INSERT INTO quarantine(source,hash,reason) SELECT ?,?,? WHERE NOT EXISTS (SELECT 1 FROM quarantine WHERE source=? AND hash=? AND reason=?)',(source,h,detail,source,h,detail))
        return {'state':'quarantine','hash':h,'reason':str(reason)[:500]}
    def ingest(self,raw,evidence_root,*,source='native',allow_fixture=False,channel='native'):
        try:
            doc=loads(raw);validate(doc)
            fixture=doc['provenance']['creation_mode']=='fixture'
            if channel not in ('native','plannotator_backfill'):raise ValueError('unknown ingestion channel')
            authority_mode='fixture' if fixture else ('plannotator_backfill' if channel=='plannotator_backfill' else doc['provenance']['creation_mode'])
            if fixture and not allow_fixture: raise ValueError('fixture requires explicit fixture lane')
            assets={}
            total=0
            for key,e in doc['evidence'].items():
                if e['verification']=='verified':
                    uri=Path(e['uri'])
                    # Absolute producer URIs are allowed only inside the explicitly approved root.
                    relative=str(uri.relative_to(Path(evidence_root).resolve())) if uri.is_absolute() else e['uri']
                    data=read_evidence(evidence_root,relative);total+=len(data)
                    if total>64*1024*1024: raise ValueError('report evidence budget exceeded')
                    if digest(data)!=e['sha256']: raise ValueError('evidence hash mismatch')
                    h=self.blob(data);assets['evidence:'+key]={'hash':h,'kind':e['kind']}
                    if e['kind'] in ('screenshot','video'): assets['evidence:'+key]['suffix']=media_suffix(data)
            for index,artifact in enumerate(doc['source_artifacts']):
                check={'kind':'source','hash':artifact['sha256'],'verification':'producer_reported_unverified'}
                cas_id=artifact.get('raib_cas_id')
                if cas_id and self.raib_root:
                    expected=artifact['sha256']
                    if cas_id.startswith('object://sha256/'):
                        if cas_id.split('/')[-1]!=expected:raise ValueError('RAIB CAS identity mismatch')
                    else:
                        db='file:'+str(self.raib_root/'catalog.sqlite3')+'?mode=ro'
                        with sqlite3.connect(db,uri=True) as c:
                            result=c.execute('SELECT sha256 FROM reference_artifact WHERE reference_id=?',(cas_id,)).fetchone()
                        if not result or result[0]!=expected:raise ValueError('RAIB reference hash mismatch')
                    data=read_evidence(self.raib_root,'objects/sha256/'+expected[:2]+'/'+expected,64*1024*1024)
                    if digest(data)!=expected:raise ValueError('RAIB source bytes corrupt')
                    self.blob(data);check['verification']='verified_read_only_cas'
                elif any(a['hash']==artifact['sha256'] for a in assets.values()):check['verification']='verified_evidence_bytes'
                assets['source:'+str(index)]=check
            raw_hash=self.blob(raw);h=self.blob(canonical(doc))
            with self.connect() as c:
                if c.execute('SELECT 1 FROM reports WHERE hash=?',(h,)).fetchone():
                    c.execute('INSERT INTO receipts(source,raw_hash,canonical_hash,state) VALUES(?,?,?,?)',(source,raw_hash,h,'duplicate'))
                    return {'state':'duplicate','hash':h,'raw_sha256':raw_hash}
                prior=c.execute('SELECT mode,report FROM reports WHERE experiment=? AND run=? ORDER BY id DESC LIMIT 1',(doc['experiment_id'],doc['run_id'])).fetchone()
                if prior and prior[0]=='native' and authority_mode=='plannotator_backfill': raise ValueError('weaker backfill cannot replace native report')
                if prior:
                    old=json.loads(prior[1])
                    if moment(doc['updated_at'])<=moment(old['updated_at']):raise ValueError('conflicting report revision')
                    previous={i['iteration_id']:i for i in old['iterations']}
                    changed=any(i['iteration_id'] in previous and previous[i['iteration_id']]['metrics']!=i['metrics'] for i in doc['iterations'])
                    if changed and not c.execute("SELECT 1 FROM events WHERE run=? AND json_extract(payload,'$.event_type')='correction'",(doc['run_id'],)).fetchone():raise ValueError('metric correction requires a correction event')
                c.execute('INSERT INTO reports(experiment,run,hash,mode,report,assets,source) VALUES(?,?,?,?,?,?,?)',(doc['experiment_id'],doc['run_id'],h,authority_mode,canonical(doc).decode(),canonical(assets).decode(),source))
                c.execute('INSERT INTO receipts(source,raw_hash,canonical_hash,state) VALUES(?,?,?,?)',(source,raw_hash,h,'imported'))
            return {'state':'imported','hash':h,'raw_sha256':raw_hash,'run_id':doc['run_id']}
        except Exception as e:
            # Invalid source bytes remain private for repair; nothing is promoted.
            return self.quarantine(source,raw,str(e))
    def event(self,raw):
        try:
            d=loads(raw);validate(d,'event');h=digest(canonical(d));raw_hash=self.blob(raw);self.blob(canonical(d))
            with self.connect() as c:
                old=c.execute('SELECT hash FROM events WHERE event_id=?',(d['event_id'],)).fetchone()
                if old:
                    if old[0]==h:return {'state':'duplicate'}
                    raise ValueError('event identity collision')
                if d['event_type']=='correction' and not c.execute('SELECT 1 FROM events WHERE event_id=? AND run=?',(d.get('corrects_event_id'),d['run_id'])).fetchone():raise ValueError('correction target absent')
                c.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',(d['event_id'],d['run_id'],d['sequence'],h,canonical(d).decode(),raw_hash))
            return {'state':'imported'}
        except Exception as e:return self.quarantine('event',raw,str(e))
    def model(self):
        with self.connect() as c:
            reports=[{'version':r[0],'hash':r[1],'report':json.loads(r[2]),'assets':json.loads(r[3]),'authority_mode':r[4],'ingestion_source':r[5]} for r in c.execute('SELECT id,hash,report,assets,mode,source FROM reports ORDER BY id')]
            for row in reports:
                row['source_receipts']=[{'source':v[0],'raw_sha256':v[1],'canonical_sha256':v[2],'state':v[3]} for v in c.execute('SELECT source,raw_hash,canonical_hash,state FROM receipts WHERE canonical_hash=?',(row['hash'],))]
                row['field_authority']='attachment_verified' if row['authority_mode']=='plannotator_backfill' else ('fixture' if row['authority_mode']=='fixture' else 'native_export_verified_bytes')
            obs=[{'source':r[0],'hash':r[1],'record':json.loads(r[2]),'state':r[3]} for r in c.execute('SELECT source,hash,payload,state FROM observations ORDER BY id')]
            quarantine=[{'source':_clean(r[0]),'hash':r[1],'reason':_clean(r[2])} for r in c.execute('SELECT source,hash,reason FROM quarantine')]
            scans=[json.loads(r[0]) for r in c.execute('SELECT summary FROM scans ORDER BY id')]
            events=[json.loads(r[0]) for r in c.execute('SELECT payload FROM events ORDER BY run,sequence')]
        return {'reports':reports,'observations':obs,'quarantine':quarantine,'scans':scans,'events':events}

def backfill(snapshot, store, attachment_roots=(), *, dry_run=True):
    """Import an explicit supported read_thread export; never enumerate unrelated chats."""
    snapshot=Path(snapshot);raw=read_evidence(snapshot.parent,snapshot.name,MAX_JSON);data=loads(raw);thread=data.get('thread',{})
    title=thread.get('subject','') or thread.get('thread_name','')
    messages=thread.get('messages',[])
    if len(messages)>500:raise ValueError('snapshot message budget exceeded')
    if not re.search(r'REA|UI.?UX',title,re.I) and not any('REA_REPORT_V1' in m.get('body','') for m in messages):raise ValueError('thread not explicitly selected REA/UIUX evidence')
    tid=thread.get('thread_id') or thread.get('id') or data.get('url','').split('thread=')[-1]
    summary={'snapshot_sha256':digest(raw),'thread_id':tid,'dry_run':dry_run,'observed':len(messages),'structured':0,'partial':0,'unmapped':0,'attachments_missing':0,'conflicts':0,'events_validated':0,'verified_append_only_extensions':0,'cursor':data.get('cursor'),'watermark_message_id':messages[-1].get('id') if messages else None,'overlap':'entire selected export; content-addressed replay','complete_history':False,'source_api':'Plannotator read_thread export'}
    for m in messages:
        mid=m.get('id','unknown');source=str(tid)+':'+mid; mh=digest(canonical(m)); records=[];seen=set()
        for a in [*m.get('attachments',[]),*m.get('inline_images',[])]:
            path=a.get('path','');p=None
            for root in attachment_roots:
                try:
                    root=Path(root).resolve();relative=str(Path(path).relative_to(root)) if Path(path).is_absolute() else path
                    p=safe_file(root,relative);b=read_evidence(root,relative);break
                except (ValueError,OSError):continue
            if p is None:
                summary['attachments_missing']+=1;records.append({'name':a.get('name','unknown'),'state':'missing','sha256':a.get('sent_sha256')});continue
            h=digest(b);extension=None
            if a.get('sent_sha256') and h!=a['sent_sha256']:
                prefix=None
                if p.suffix.lower()=='.jsonl':
                    hasher=hashlib.sha256();length=0
                    for line in b.splitlines(keepends=True):
                        hasher.update(line);length+=len(line)
                        if hasher.hexdigest()==a['sent_sha256']:prefix=b[:length];break
                if prefix is None:
                    if not dry_run:store.quarantine(source,b,'attachment hash conflicts with published source')
                    summary['conflicts']+=1;records.append({'name':p.name,'state':'changed_since_publication','observed_sha256':h,'published_sha256':a['sent_sha256']});continue
                extension={'current_sha256':h,'published_prefix_sha256':a['sent_sha256'],'state':'verified_append_only_extension','note':'Only the exact hash-matching published prefix is historical evidence; appended events remain separate'}
                if not dry_run:store.blob(b)
                b=prefix;h=digest(b);summary['verified_append_only_extensions']+=1
            if h in seen:continue
            seen.add(h)
            entry={'name':p.name,'sha256':h,'state':'observed'}
            if extension:entry['source_extension']=extension
            if p.suffix.lower()=='.json':
                try:
                    doc=loads(b)
                    if isinstance(doc,dict) and 'schema_version' in doc and 'run_id' in doc:
                        validate(doc);entry['state']='structured_report';summary['structured']+=1
                        if not dry_run:entry['import']=store.ingest(b,root,source=source,allow_fixture=doc['provenance']['creation_mode']=='fixture',channel='plannotator_backfill')
                    else:
                        entry['state']='checkable_log';entry['numeric_observations']=log_numbers(doc)
                except Exception as e:
                    entry['state']='invalid_json';entry['reason']=_clean(str(e))
                    if not dry_run:store.quarantine(source,b,str(e))
            elif p.suffix.lower()=='.jsonl':
                entry['state']='event_stream';entry['events']=[]
                for line in b.splitlines():
                    if not line.strip():continue
                    try:
                        validate(loads(line),'event');summary['events_validated']+=1
                        if not dry_run:entry['events'].append(store.event(line))
                    except Exception as exc:
                        entry['events'].append({'state':'invalid','reason':_clean(str(exc))})
                        if not dry_run:store.quarantine(source,line,str(exc))
            elif p.suffix.lower() in ('.png','.jpg','.jpeg','.webp','.mp4','.webm'):
                try:entry['suffix']=media_suffix(b);entry['state']='visual_evidence_only'
                except ValueError:entry['state']='unsupported_media'
            elif p.suffix.lower() in ('.zip','.tar','.gz','.tgz'):
                entry['state']='archive_rejected_no_extraction'
                if not dry_run:store.quarantine(source,b,'archive attachments are not an ingestion format')
            else:entry['state']='non_executable_attachment'
            if not dry_run:store.blob(b)
            records.append(entry)
        # Narrative alone never becomes a valid report or a numeric score.
        observation={'message_id':mid,'thread_id':tid,'title':title,'timestamp':m.get('created_at'),'body':m.get('body','')[:12000],'attachments':records,'scores':{'status':'missing','value':None},'rea_invocation':'unverified unless a linked structured log proves it','field_provenance':{'body':'text_extracted','scores':'missing'},'reason':'Historical observation; required artifact/objective/environment facts are not synthesized'}
        state='partial' if records else 'unmapped';summary[state]+=1
        if not dry_run:
            source_records=[{k:v for k,v in a.items() if k not in ('import','events')} for a in records]
            mh=digest(canonical({'message':m,'attachment_observations':source_records}))
            with store.connect() as c:c.execute('INSERT OR IGNORE INTO observations(source,hash,payload,state) VALUES(?,?,?,?)',(source,mh,canonical(observation).decode(),state))
    if not dry_run:
        store.blob(raw)
        with store.connect() as c:c.execute('INSERT INTO scans(source,hash,summary) VALUES(?,?,?)',(str(tid),digest(raw),canonical(summary).decode()))
    return summary

def comparable(report_a,metric_a,report_b,metric_b):
    return all(metric_a.get(k)==metric_b.get(k) for k in ('metric_id','unit','direction','method','tool_version')) and bool(report_a['execution']['environment'].get('viewport_config')) and report_a['execution']['environment'].get('viewport_config')==report_b['execution']['environment'].get('viewport_config') and report_a['target_reference']==report_b['target_reference'] and {a['sha256'] for a in report_a['source_artifacts']}=={a['sha256'] for a in report_b['source_artifacts']}

def log_numbers(doc,path='',budget=100):
    """Exact numeric JSON pointers only; arbitrary private log payloads stay in blobs."""
    out=[]
    if isinstance(doc,dict):
        for k,v in doc.items():
            pointer=path+'/'+str(k).replace('~','~0').replace('/','~1')
            if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and re.fullmatch(r'(?i)(numPassedTests|numFailedTests|passed|failed|passes|failures|tests|errors|elapsed_seconds|peak_rss_kib|p95_ms|overflows)',str(k)):
                out.append({'json_pointer':pointer,'value':v,'semantics':'reported log field; not a quality score'})
            elif isinstance(v,dict):out.extend(log_numbers(v,pointer,budget-len(out)))
            if len(out)>=budget:return out[:budget]
    return out

def public(value):
    if isinstance(value,str):return _clean(value)
    if isinstance(value,list):return [public(x) for x in value]
    if isinstance(value,dict):return {_clean(str(k)):public(v) for k,v in value.items()}
    return value

def trends(report):
    e=lambda x:html.escape(str(x),quote=True)
    series={}
    for iteration in report['iterations']:
        for m in iteration['metrics']:
            viewports=tuple(sorted({report['evidence'][ref]['viewport'] for ref in m['evidence_refs'] if report['evidence'][ref].get('viewport')})) or ('unknown',)
            key=(m['metric_id'],m['method'],m.get('tool_version'),m['unit'],m['direction'],viewports)
            series.setdefault(key,[]).append((iteration['index'],m))
    charts=[]
    for key,points in series.items():
        measured=[(x,m['value']) for x,m in points if m['status']=='measured']
        if not measured:continue
        lo=min(v for _,v in measured);hi=max(v for _,v in measured);span=hi-lo or 1;maxindex=max(x for x,_ in points) or 1
        circles=''.join('<circle cx="'+str(35+x/maxindex*480)+'" cy="'+str(150-(v-lo)/span*110)+'" r="5"><title>Iteration '+e(x)+': '+e(v)+' '+e(key[3])+'</title></circle>' for x,v in measured)
        best='Unavailable: environment fingerprint missing'
        if report['execution']['environment'].get('viewport_config') and key[4] in ('higher','lower') and key[5] and 'unknown' not in key[5]:
            best=str((max if key[4]=='higher' else min)(measured,key=lambda p:p[1])[0])
        charts.append('<section><h3>'+e(key[0])+' trend</h3><p>'+e(key[3])+' · '+e(key[4])+' · '+e(key[1])+' '+e(key[2])+' · viewport '+e(key[5])+'</p><svg viewBox="0 0 560 190" role="img" aria-label="Measured iteration values; missing points omitted"><path d="M30 20V160H540" fill="none" stroke="#586780"/><g fill="#1949a6">'+circles+'</g><text x="30" y="184">Iteration index; missing measurements are gaps</text></svg><p>Best comparable iteration: '+e(best)+'</p></section>')
    return ''.join(charts)

def comparisons(model):
    """Rank only matched repeated executions; different scenarios remain separate."""
    e=lambda x:html.escape(str(x),quote=True);latest={}
    for row in model['reports']:
        if row['authority_mode']=='fixture':continue
        d=row['report'];latest[(d['experiment_id'],d['run_id'])]=d
    groups={}
    for d in latest.values():
        if not d['iterations']:continue
        for m in d['iterations'][-1]['metrics']:
            if m['status']!='measured':continue
            key=canonical({'domain':d['domain'],'target':d['target_reference'],'sources':sorted(a['sha256'] for a in d['source_artifacts']),'environment':d['execution']['environment'],'metric':{k:m.get(k) for k in ('metric_id','method','tool_version','unit','direction','evaluator')}})
            groups.setdefault(key,[]).append((d,m))
    rows=[]
    for items in groups.values():
        can_rank=len(items)>1 and bool(items[0][0]['execution']['environment'].get('viewport_config')) and items[0][1]['direction'] in ('higher','lower')
        items.sort(key=lambda pair:pair[1]['value'],reverse=items[0][1]['direction']=='higher')
        for index,(d,m) in enumerate(items):
            rows.append('<tr><th scope="row">'+e(d['run_id'])+'</th><td>'+e(m['metric_id'])+'</td><td>'+e(m['value'])+' '+e(m['unit'])+'</td><td>'+e(m['method']+' / '+m.get('tool_version','unavailable'))+'</td><td>'+e(index+1 if can_rank else 'No matched peer; not ranked')+'</td></tr>')
    return '<section><h2>Cross-run measured comparisons</h2><p>Last recorded iteration per run. Fixtures and missing/estimated values excluded. Rankings require identical source, target, environment, evaluator and metric method/version; they confer no promotion authority.</p><div class="scroll" tabindex="0" role="region" aria-label="Cross-run metric comparisons"><table><caption>Methodologically matched values only</caption><tr><th>Run</th><th>Metric</th><th>Value/unit</th><th>Method/version</th><th>Matched cohort rank</th></tr>'+''.join(rows)+'</table></div></section>'

def visual_comparisons(report,record_hash,assets):
    """Use explicit measured SSIM evidence links; never infer scores from pixels."""
    e=lambda x:html.escape(str(x),quote=True);groups={}
    for it in report['iterations']:
        for m in it['metrics']:
            if m['status']!='measured' or not re.match(r'^visual\.ssim(?:\.|$)',m['metric_id']):continue
            images=[key for key in m['evidence_refs'] if report['evidence'][key]['kind']=='screenshot' and (record_hash,key) in assets]
            refs=[key for key in images if 'reference' in report['evidence'][key].get('caption','').lower()]
            candidates=[key for key in images if key not in refs]
            if len(refs)!=1 or len(candidates)!=1:continue
            viewport=report['evidence'][refs[0]].get('viewport')
            if not viewport or viewport!=report['evidence'][candidates[0]].get('viewport'):continue
            group=(viewport,m['method'],m.get('tool_version'),m['unit'],refs[0]);groups.setdefault(group,[]).append((it['index'],m['value'],candidates[0]))
    sections=[]
    for group,points in groups.items():
        first=min(points);best=max(points,key=lambda x:x[1]);choices=[('Source reference',group[4]),('First measured replica · iteration '+str(first[0]),first[2])]
        if report['execution']['environment'].get('viewport_config'):choices.append(('SSIM-best candidate · iteration '+str(best[0])+' (not an overall acceptance)',best[2]))
        figures=''.join('<figure data-viewport="'+e(group[0])+'"><a href="'+e(assets[(record_hash,key)])+'"><img loading="lazy" src="'+e(assets[(record_hash,key)])+'" alt="'+e(label+' '+group[0])+'"></a><figcaption>'+e(label)+'</figcaption></figure>' for label,key in choices)
        sections.append('<section><h3>Source / replica / measured best · '+e(group[0])+'</h3><p>'+e(group[1])+' / '+e(group[2])+' · first '+e(first[1])+' · best '+e(best[1])+' '+e(group[3])+'</p><div class="compare">'+figures+'</div><p>Compare accessibility and functional regressions separately. Selection uses recorded metrics, not a new visual judgment.</p></section>')
    return ''.join(sections)

def render(model, assets):
    e=lambda x:html.escape(str(x),quote=True)
    sections=[]
    for row in sorted(model['reports'],key=lambda x:(x['authority_mode']=='fixture',x['version'])):
        d=row['report'];its=[]
        for it in d['iterations']:
            values=''.join('<tr><th scope="row">'+e(m['metric_id'])+'</th><td>'+e(m.get('value') if m['status']=='measured' else m['status']+' (no measured value)')+'</td><td>'+e(m['unit']+' · '+m['direction'])+'</td><td>'+e(m['method']+' / '+m.get('tool_version','unavailable'))+'</td><td>'+e(m['evaluator'])+'</td></tr>' for m in it['metrics'])
            pics=''.join('<figure data-viewport="'+e(d['evidence'][x].get('viewport','unknown'))+'"><a href="'+e(assets[(row['hash'],x)])+'"><img loading="lazy" src="'+e(assets[(row['hash'],x)])+'" alt="'+e(d['evidence'][x].get('caption',x))+'"></a><figcaption>'+e(d['evidence'][x].get('caption',x))+' · '+e(d['evidence'][x].get('viewport','viewport unavailable'))+'</figcaption></figure>' for x in it['evidence_refs'] if (row['hash'],x) in assets and d['evidence'][x]['kind']=='screenshot')
            pics+=''.join('<figure><video controls preload="metadata" src="'+e(assets[(row['hash'],x)])+'" aria-label="'+e(d['evidence'][x].get('caption',x))+'"></video><figcaption>'+e(d['evidence'][x].get('caption',x))+' · original recording</figcaption></figure>' for x in it['evidence_refs'] if (row['hash'],x) in assets and d['evidence'][x]['kind']=='video')
            its.append('<details open><summary>Iteration '+e(it['index'])+' · '+e(it['stage'])+' · gate '+e(it['gate'])+'</summary><div class="compare">'+pics+'</div><div class="scroll" tabindex="0" role="region" aria-label="Iteration metrics"><table><caption>Recorded values; missing is not zero</caption><tr><th>Metric</th><th>Value/status</th><th>Unit/direction</th><th>Method/version</th><th>Evaluator</th></tr>'+values+'</table></div><p>Candidate '+e(it['candidate_revision'])+' · defects '+e(len(it['defects']))+'</p></details>')
        kind={'native':'Native report — measured status per metric','fixture':'FIXTURE — synthetic validation only','plannotator_backfill':'Verified reconstructed report'}.get(row['authority_mode'],'Partial')
        its.insert(0,trends(d))
        its.insert(0,visual_comparisons(d,row['hash'],assets))
        decision=d.get('decision',{})
        its.insert(0,'<p class="badge">Recorded verdict: '+e(decision.get('verdict','not evaluated'))+' · producer promotion flag: '+e(decision.get('approved_for_promotion',False))+'</p><p>'+e(_clean(decision.get('reason','No decision recorded')))+'</p>')
        timeline=[event for event in model['events'] if event['run_id']==d['run_id'] and event['experiment_id']==d['experiment_id']]
        its.append('<details><summary>Recorded lifecycle timeline ('+str(len(timeline))+')</summary><ol>'+''.join('<li>'+e(v['timestamp'])+' · sequence '+e(v['sequence'])+' · '+e(v['event_type'])+' · payload '+e(v['payload_sha256'])+'</li>' for v in timeline)+'</ol></details>')
        proof={'rea_invocations':d['execution']['rea_invocations'],'independence_is_reported_not_authenticated':d['execution']['independent_evaluation'],'evidence_hashes':{k:v['sha256'] for k,v in d['evidence'].items()},'source_artifacts':d['source_artifacts'],'source_checks':[v for k,v in row['assets'].items() if k.startswith('source:')],'metrics':[{ 'iteration':i['iteration_id'],'metrics':i['metrics']} for i in d['iterations']]}
        its.append('<details><summary>Metric methods, hashes and REA invocation provenance</summary><pre>'+e(json.dumps(public(proof),indent=2))+'</pre></details>')
        its.append('<details><summary>Importer receipts (separate from immutable producer provenance)</summary><pre>'+e(json.dumps(public({'field_authority':row.get('field_authority'),'source':row.get('ingestion_source'),'receipts':row.get('source_receipts')}),indent=2))+'</pre></details>')
        recordings=''.join('<figure><video controls preload="metadata" src="'+e(assets[(row['hash'],key)])+'" aria-label="'+e(value.get('caption',key))+'"></video><figcaption>'+e(value.get('caption',key))+' · <a href="'+e(assets[(row['hash'],key)])+'">Open original verified recording</a></figcaption></figure>' for key,value in d['evidence'].items() if value['kind']=='video' and (row['hash'],key) in assets)
        if recordings:its.append('<section><h3>Recorded interaction evidence</h3><div class="compare">'+recordings+'</div></section>')
        sections.append('<article id="run-'+digest(d['run_id'].encode())[:12]+'"><h2>'+e(d['experiment_id'])+' / '+e(d['run_id'])+'</h2><p class="badge">'+e(kind)+' · '+e(d['status'])+' · version '+e(row['version'])+'</p><p>'+e(d['objective'])+'</p><p>REA calls recorded: '+e(len(d['execution']['rea_invocations']))+' · independent evaluation reported: '+e(d['execution']['independent_evaluation'])+' · resource measurements: '+e(d['resource_usage'])+'</p>'+''.join(its)+'<details><summary>Provenance and lifecycle</summary><pre>'+e(json.dumps(public({'provenance':d['provenance'],'publication':d['publication'],'backfill':d['backfill'],'decision':d.get('decision')}),indent=2))+'</pre></details></article>')
    for o in model['observations']:
        r=o['record'];pictures=''.join('<figure><img loading="lazy" src="assets/'+e(a['sha256']+a['suffix'])+'" alt="Historical evidence '+e(a['name'])+'"><figcaption>'+e(a['name'])+' · visual evidence only</figcaption></figure>' for a in r['attachments'] if a.get('state')=='visual_evidence_only' and a.get('suffix') in ('.png','.jpg','.webp'))
        tid=r['thread_id']
        if re.fullmatch(r'msg_[A-Za-z0-9]+',str(tid)):
            pictures='<p><a href="http://localhost:40861/#thread='+e(tid)+'" rel="noreferrer">Original Plannotator thread (existing tunnel required)</a></p>'+pictures
        sections.append('<article><h2>'+e(r['title'])+'</h2><p class="badge">Historical '+e(o['state'])+' · scores MISSING · REA usage unverified</p><p>Message '+e(r['message_id'])+' · snapshot '+e(o['hash'])+'</p><div class="compare">'+pictures+'</div><details><summary>Original reported narrative and attachment provenance</summary><pre>'+e(_clean(r['body']))+'</pre><pre>'+e(json.dumps(public(r['attachments']),indent=2))+'</pre></details></article>')
    controls='<fieldset><legend>Evidence viewport filter (unknown geometry appears under All)</legend>'+''.join('<label><input type="radio" name="viewport" id="vp-'+v+'" '+('checked' if v=='all' else '')+'>'+v.title()+'</label> ' for v in ('all','desktop','tablet','mobile'))+'</fieldset><style>'+''.join('main:has(#vp-'+v+':checked) figure:not([data-viewport="'+v+'"]) {display:none}' for v in ('desktop','tablet','mobile'))+' video{max-width:100%}fieldset{padding:18px}label{margin-right:12px}article{overflow-wrap:anywhere}</style>'
    sections.insert(0,controls)
    sections.insert(0,comparisons(model))
    real=[x for x in model['reports'] if x['authority_mode']!='fixture']
    measured=sum(m['status']=='measured' for row in real for it in row['report']['iterations'] for m in it['metrics'])
    missing=sum(m['status']=='missing' for row in real for it in row['report']['iterations'] for m in it['metrics'])
    sections.insert(0,'<section><h2>Measurement coverage</h2><p>Real report versions '+str(len(real))+' · measured metric observations '+str(measured)+' · explicitly missing '+str(missing)+' · fixtures '+str(len(model['reports'])-len(real))+'</p><p>Independent evaluation is producer-reported, not authenticated by this dashboard. REA and RAIB limitations remain in each record.</p></section>')
    return '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>REA Experiments · AI Factory</title><style>body{font:16px system-ui;color:#17243b;background:#f3f5fa;margin:0;padding:24px}main{max-width:1280px;margin:auto}a{color:#1949a6}article,section{background:white;padding:24px;margin:20px 0;border:1px solid #bdc8d8;border-radius:14px}.badge{background:#e7edf9;padding:10px}.compare{display:flex;gap:16px;flex-wrap:wrap}figure{margin:0;flex:1 1 300px}img{width:100%;height:300px;object-fit:contain}pre{white-space:pre-wrap;overflow-wrap:anywhere}.scroll{overflow:auto}table{border-collapse:collapse;min-width:620px;width:100%}td,th{padding:12px;border-bottom:1px solid #ccd3df;text-align:left}summary{cursor:pointer;padding:10px}summary:focus-visible,a:focus-visible,[tabindex]:focus-visible{outline:3px solid #1949a6}svg{max-width:100%}</style><body><main><a href="/">Factory portal</a> · <a href="/performance/">Factory performance</a><h1>REA experiment evidence</h1><!--STALE--><p>Read-only candidate view. Fixture, native measured, reconstructed and partial history remain separate. No promotion authority.</p><section><h2>Overview</h2><p>Report versions '+str(len(model['reports']))+' · historical observations '+str(len(model['observations']))+' · quarantined '+str(len(model['quarantine']))+'</p><p>Unknown scores stay missing. Scores across unmatched methods or environments are not ranked.</p></section>'+''.join(sections)+'<section><h2>Backfill and operator health</h2><pre>'+e(json.dumps(public({'scans':model['scans'],'quarantine':model['quarantine']}),indent=2))+'</pre><p>Refresh isolated from FIES. Last-good releases retained. Optional telemetry is non-blocking. See manifest.json and status.json.</p></section></main></body></html>'

def publish(store,root):
    root=Path(root);(root/'releases').mkdir(parents=True,exist_ok=True);tmp=root/f'.build-{os.getpid()}-{time.time_ns()}';tmp.mkdir();(tmp/'assets').mkdir()
    try:
        model=store.model();assets={}
        for row in model['reports']:
            for key,a in row['assets'].items():
                if a.get('suffix'):
                    name=a['hash']+a['suffix'];data=(store.blobs/a['hash']).read_bytes()
                    if digest(data)!=a['hash']:raise ValueError('stored media corrupt')
                    (tmp/'assets'/name).write_bytes(data);assets[(row['hash'],key.removeprefix('evidence:'))]='assets/'+name
        for o in model['observations']:
            for a in o['record']['attachments']:
                if a.get('state')=='visual_evidence_only' and a.get('suffix'):
                    data=(store.blobs/a['sha256']).read_bytes()
                    if digest(data)!=a['sha256']:raise ValueError('historical media corrupt')
                    (tmp/'assets'/(a['sha256']+a['suffix'])).write_bytes(data)
        (tmp/'index.html').write_text(render(model,assets))
        (tmp/'data.json').write_text(json.dumps(public(model),sort_keys=True))
        hits=leak_scan(tmp)
        if hits:raise ValueError('publication leak scan failed')
        manifest={str(p.relative_to(tmp)):digest(p.read_bytes()) for p in tmp.rglob('*') if p.is_file()};rid=digest(canonical(manifest))[:12]
        (tmp/'manifest.json').write_bytes(canonical({'schema_version':'1.0.0','schema_sha256':REPORT_SHA,'files':manifest,'release':rid}))
        dst=root/'releases'/rid
        if not dst.exists():os.replace(tmp,dst)
        else:
            import shutil;shutil.rmtree(tmp)
        _swap_current(root,rid);return _status(root,state='ok',release=rid,last_success_at=datetime.now(timezone.utc).isoformat())
    except Exception as exc:
        mark_stale(root,str(exc));raise
    finally:
        if tmp.exists():
            import shutil;shutil.rmtree(tmp)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--store',required=True);ap.add_argument('--raib-root');sub=ap.add_subparsers(dest='command',required=True)
    p=sub.add_parser('ingest');p.add_argument('report');p.add_argument('--evidence-root',required=True);p.add_argument('--fixture',action='store_true')
    p=sub.add_parser('events');p.add_argument('jsonl')
    p=sub.add_parser('backfill');p.add_argument('snapshot');p.add_argument('--attachment-root',action='append',default=[]);p.add_argument('--apply',action='store_true')
    p=sub.add_parser('publish');p.add_argument('output')
    a=ap.parse_args();s=Store(a.store,a.raib_root)
    if a.command=='ingest':
        p=Path(a.report);result=s.ingest(read_evidence(p.parent,p.name,MAX_JSON),a.evidence_root,allow_fixture=a.fixture)
    elif a.command=='events':
        p=Path(a.jsonl);result=[s.event(x) for x in read_evidence(p.parent,p.name,MAX_JSON).splitlines() if x.strip()]
    elif a.command=='backfill':result=backfill(a.snapshot,s,a.attachment_root,dry_run=not a.apply)
    else:result=publish(s,a.output)
    print(json.dumps(result))
    if (isinstance(result,dict) and result.get('state')=='quarantine') or (isinstance(result,list) and any(x.get('state')=='quarantine' for x in result)):
        raise SystemExit(2)
if __name__=='__main__':main()
