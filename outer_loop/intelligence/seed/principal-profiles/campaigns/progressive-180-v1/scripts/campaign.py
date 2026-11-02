#!/usr/bin/env python3
"""Standalone scenario index/ledger and human-guided Claude Desktop workflow.
No hidden Claude Desktop automation, no autonomous model execution.
"""
import argparse, hashlib, json, re, sqlite3, datetime, pathlib, sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def manifest():return json.loads((ROOT/'MANIFEST.json').read_text())
def source(sid):
    matches=[x for x in manifest()['scenario_files'] if x['id']==sid]
    if not matches:raise SystemExit('Unknown scenario id: '+sid)
    x=matches[0];p=ROOT/x['path'];raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=x['sha256']:raise SystemExit('Manifest hash mismatch '+sid)
    return json.loads(raw)
def conn(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path);db.execute('PRAGMA journal_mode=WAL')
    db.execute("""CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY,scenario_id TEXT NOT NULL,stage INT NOT NULL,status TEXT NOT NULL,started TEXT NOT NULL,updated TEXT NOT NULL,notes TEXT NOT NULL,artifact_dir TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT NOT NULL,kind TEXT NOT NULL,created TEXT NOT NULL,details TEXT NOT NULL)""")
    db.commit();return db
def main():
 p=argparse.ArgumentParser(description='Claude Desktop research campaign companion (manual/external runtime only)')
 p.add_argument('--state',default=str(ROOT/'local-state'/'campaign.sqlite3'))
 sub=p.add_subparsers(dest='cmd',required=True)
 sub.add_parser('validate');sub.add_parser('status')
 x=sub.add_parser('list');x.add_argument('--stage',type=int);x.add_argument('--domain')
 x=sub.add_parser('show');x.add_argument('scenario_id')
 x=sub.add_parser('next');x.add_argument('--stage',type=int,default=1)
 x=sub.add_parser('begin');x.add_argument('scenario_id');x.add_argument('--run-id')
 x=sub.add_parser('record');x.add_argument('run_id');x.add_argument('status',choices=['completed','failed','blocked','needs_review']);x.add_argument('--notes',default='')
 x=sub.add_parser('history');x.add_argument('--limit',type=int,default=30)
 a=p.parse_args();m=manifest()
 if a.cmd=='validate':
  for x in m['scenario_files']:source(x['id'])
  assert len(m['scenario_files'])==180
  print('VALID: 180 cases, SHA256 manifest checked');return
 if a.cmd=='list':
  for x in m['scenario_files']:
   if (a.stage is None or x['stage']==a.stage) and (not a.domain or a.domain in x['domains']):print(x['id'], 'stage',x['stage'],','.join(x['domains']))
  return
 if a.cmd=='show':print(json.dumps(source(a.scenario_id),indent=2));return
 db=conn(pathlib.Path(a.state))
 if a.cmd=='status':
  for row in db.execute('SELECT status,count(*) FROM runs GROUP BY status'):print(*row)
  print('total scenarios',len(m['scenario_files']));return
 if a.cmd=='next':
  done={r[0] for r in db.execute("SELECT DISTINCT scenario_id FROM runs WHERE status IN ('completed','needs_review')")}
  for x in m['scenario_files']:
   if x['stage']==a.stage and x['id'] not in done:
    print(x['id']);return
  print('No uncompleted scenarios in stage',a.stage);return
 if a.cmd=='begin':
  c=source(a.scenario_id)
  if a.run_id and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}',a.run_id):raise SystemExit('Unsafe run id')
  rid=a.run_id or c['id']+'-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
  folder=pathlib.Path(a.state).parent/'runs'/rid
  if folder.exists():raise SystemExit('Run directory exists')
  folder.mkdir(parents=True)
  (folder/'scenario.json').write_text(json.dumps(c,indent=2)+'\n')
  (folder/'RUN_TEMPLATE.md').write_text(f"""# Run {rid}

Scenario: {c['id']}

## Execution environment
Principal profile/version:
Executor and model/version:
Approved skills/MCPs available:

## Decisions and methodology

## Real tool execution evidence

## Artifact links and hashes

## Independent checks and reviewer

## Failure analysis and candidate proposal

## Limitations, unknowns and approvals
""")
  with db:
   db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',(rid,c['id'],c['stage'],'running',now(),now(),' ',str(folder)))
   db.execute('INSERT INTO events(run_id,kind,created,details) VALUES(?,?,?,?)',(rid,'begun',now(),json.dumps({'scenario_sha256':hashlib.sha256((folder/'scenario.json').read_bytes()).hexdigest()})))
  print(json.dumps({'run_id':rid,'folder':str(folder),'scenario':c['id']},indent=2));return
 if a.cmd=='record':
  with db:
   n=db.execute('UPDATE runs SET status=?,updated=?,notes=? WHERE run_id=?',(a.status,now(),a.notes,a.run_id)).rowcount
   if not n:raise SystemExit('Unknown run_id')
   db.execute('INSERT INTO events(run_id,kind,created,details) VALUES(?,?,?,?)',(a.run_id,'status_'+a.status,now(),json.dumps({'notes':a.notes})))
  print('Recorded',a.run_id,a.status);return
 if a.cmd=='history':
  for row in db.execute('SELECT run_id,scenario_id,status,updated,artifact_dir FROM runs ORDER BY updated DESC LIMIT ?', (a.limit,)):print(' | '.join(map(str,row)))
if __name__=='__main__':main()
