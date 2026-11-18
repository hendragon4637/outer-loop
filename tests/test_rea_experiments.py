import base64
import copy
import importlib.util
import json
import hashlib
import threading
import urllib.request
import urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer
import pytest
from outer_loop.intelligence import rea_experiments as r

@pytest.fixture
def report():
    return json.loads((Path(__file__).parent/'fixtures/rea/example-report.fixture.json').read_text())

@pytest.fixture
def store(tmp_path):return r.Store(tmp_path/'store')

def metric_report(report,tmp_path):
    d=copy.deepcopy(report);raw=b'{"fixture_measurement":2}';(tmp_path/'metric.json').write_bytes(raw)
    d['evidence']={'metric':{'uri':'metric.json','sha256':r.digest(raw),'kind':'json','verification':'verified'}}
    d['iterations']=[{'iteration_id':'fixture-iteration','index':0,'stage':'baseline','started_at':d['created_at'],'ended_at':d['created_at'],'candidate_revision':'fixture','metrics':[{'metric_id':'ui.overflows','status':'measured','value':2,'unit':'count','direction':'lower','method':'fixture-only','tool_version':'1','evidence_refs':['metric'],'evaluator':'automated'}],'evidence_refs':['metric'],'gate':'partial','defects':[]}]
    return d

def test_frozen_fixture(report,store,tmp_path):
    r.validate(report)
    assert store.ingest(r.canonical(report),tmp_path)['state']=='quarantine'
    assert store.ingest(r.canonical(report),tmp_path,allow_fixture=True)['state']=='imported'
    assert store.ingest(r.canonical(report),tmp_path,allow_fixture=True)['state']=='duplicate'

@pytest.mark.parametrize('mutate',[
    lambda d:d.pop('objective'),lambda d:d.update(schema_version='9.0'),
    lambda d:d['source_artifacts'][0].update(sha256='bad'),
    lambda d:d.update(created_at='yesterday'),lambda d:d.update(status='promoted'),
    lambda d:d['provenance'].update(schema_sha256='0'*64),
    lambda d:d['execution'].update(iteration_budget=0),
    lambda d:d.update(untrusted_extra=True),
])
def test_contract_rejects(report,mutate):
    mutate(report)
    with pytest.raises(Exception):r.validate(report)

@pytest.mark.parametrize('mutation',[
    lambda m:m.update(value='two'),lambda m:m.update(evidence_refs=[]),
    lambda m:m.update(evidence_refs=['absent']),lambda m:m.pop('tool_version'),
    lambda m:m.update(status='missing',value=0),lambda m:m.update(status='invalid',value=9),
])
def test_metric_semantics(report,tmp_path,mutation):
    d=metric_report(report,tmp_path);mutation(d['iterations'][0]['metrics'][0])
    with pytest.raises(Exception):r.validate(d)

def test_verified_bytes_and_missing_values(report,store,tmp_path):
    d=metric_report(report,tmp_path)
    assert store.ingest(r.canonical(d),tmp_path,allow_fixture=True)['state']=='imported'
    (tmp_path/'metric.json').write_text('tampered')
    assert store.ingest(r.canonical(d),tmp_path,allow_fixture=True)['state']=='quarantine'
    d['iterations'][0]['metrics'][0].update(status='missing',value=None,evidence_refs=[])
    r.validate(d)

@pytest.mark.parametrize('path',['../secret','/etc/passwd','a/../../secret',''])
def test_paths(tmp_path,path):
    with pytest.raises((ValueError,OSError)):r.safe_file(tmp_path,path)

def test_symlinks_and_size(tmp_path):
    p=tmp_path/'original';p.write_text('private');(tmp_path/'link').symlink_to(p)
    with pytest.raises(ValueError):r.read_evidence(tmp_path,'link')
    (tmp_path/'dir').symlink_to(tmp_path,target_is_directory=True)
    with pytest.raises(ValueError):r.read_evidence(tmp_path,'dir/original')
    with pytest.raises(ValueError):r.read_evidence(tmp_path,'original',2)

@pytest.mark.parametrize('raw',[b'{"a":1,"a":2}',b'{"x":NaN}',b'{}'*(r.MAX_JSON//2+1)])
def test_strict_json(raw):
    with pytest.raises(ValueError):r.loads(raw)

def event(sequence=0,id='fixture-event-000',kind='run_started',**extra):
    payload={'fixture':True};return {'schema_version':'1.0.0','event_id':id,'experiment_id':'fixture-experiment','run_id':'fixture-run','sequence':sequence,'timestamp':'2026-11-18T06:00:00Z','event_type':kind,'payload':payload,'payload_sha256':r.digest(r.canonical(payload)),'producer':'pytest-fixture',**extra}

def test_events_collision_correction(store):
    a=event();assert store.event(r.canonical(a))['state']=='imported'
    assert store.event(r.canonical(a))['state']=='duplicate'
    assert store.event(r.canonical(event(id='fixture-event-other')))['state']=='quarantine'
    assert store.event(r.canonical(event(1,'fixture-event-correct','correction',corrects_event_id=a['event_id'])))['state']=='imported'
    assert len(store.model()['events'])==2

def test_event_hash_and_correction_target(store):
    a=event();a['payload_sha256']='0'*64;assert store.event(r.canonical(a))['state']=='quarantine'
    assert store.event(r.canonical(event(kind='correction',corrects_event_id='unknown')))['state']=='quarantine'

def snapshot(tmp_path,messages,title='REA_REPORT_V1 fixture'):
    p=tmp_path/'snapshot.json';p.write_bytes(r.canonical({'thread':{'id':'thread-fixture','subject':title,'messages':messages},'cursor':1}));return p

def test_backfill_dry_replay_edits_missing(store,tmp_path):
    m={'id':'fixture-message','body':'No scores recorded','created_at':'2026-11-18T06:00:00Z','attachments':[{'name':'gone.json','path':'gone.json'}]}
    p=snapshot(tmp_path,[m]);s=r.backfill(p,store,[tmp_path]);assert s['attachments_missing']==1 and not store.model()['observations']
    r.backfill(p,store,[tmp_path],dry_run=False);r.backfill(p,store,[tmp_path],dry_run=False)
    assert len(store.model()['observations'])==1
    m['body']='Correction: still no scores';p=snapshot(tmp_path,[m]);r.backfill(p,store,[tmp_path],dry_run=False)
    assert len(store.model()['observations'])==2
    assert all(x['record']['scores']['value'] is None for x in store.model()['observations'])

def test_structured_backfill(report,store,tmp_path):
    p=tmp_path/'report.json';p.write_bytes(r.canonical(report))
    snap=snapshot(tmp_path,[{'id':'structured-message','body':'REA_REPORT_V1 fixture only','attachments':[{'path':'report.json','sent_sha256':r.digest(p.read_bytes())}]}])
    s=r.backfill(snap,store,[tmp_path],dry_run=False);assert s['structured']==1
    assert store.model()['reports'][0]['report']['provenance']['creation_mode']=='fixture'

def test_changed_attachment_and_unrelated(store,tmp_path):
    p=tmp_path/'log.json';p.write_text('{}');s=snapshot(tmp_path,[{'id':'m','attachments':[{'path':'log.json','sent_sha256':'0'*64}]}]);assert r.backfill(s,store,[tmp_path])['conflicts']==1
    s=snapshot(tmp_path,[{'id':'m','body':'private unrelated'}],title='unrelated')
    with pytest.raises(ValueError):r.backfill(s,store)

def test_log_only_and_image_html_safety(store,tmp_path):
    (tmp_path/'log.json').write_text('{"passes":3}')
    (tmp_path/'unsafe.html').write_text('<script>steal()</script>')
    p=snapshot(tmp_path,[{'id':'m','body':'<img src=x onerror=steal()>','attachments':[{'path':'log.json'},{'path':'unsafe.html'}]}])
    r.backfill(p,store,[tmp_path],dry_run=False)
    assert store.model()['observations'][0]['record']['attachments'][0]['state']=='checkable_log'
    assert store.model()['observations'][0]['record']['scores']['status']=='missing'
    out=tmp_path/'publish';r.publish(store,out);h=(out/'current/index.html').read_text();assert '<script>steal()' not in h and '&lt;img' in h

def test_publish_stale_rollback(report,store,tmp_path,monkeypatch):
    store.ingest(r.canonical(report),tmp_path,allow_fixture=True);out=tmp_path/'publish';a=r.publish(store,out);old=(out/'current').resolve()
    assert not r.leak_scan(out/'current')
    monkeypatch.setattr(r,'render',lambda *_:(_ for _ in ()).throw(ValueError('refresh failed')))
    with pytest.raises(ValueError):r.publish(store,out)
    assert 'STALE' in (out/'current/index.html').read_text()
    assert old.exists();r._swap_current(out,a['release']);assert (out/'current').resolve()==old

def test_comparison_and_metric_revision(report,store,tmp_path):
    d=metric_report(report,tmp_path);d['execution']['environment']['viewport_config']='chromium:dpr1:fonts-fixed:data-fixture:seed1'
    m=d['iterations'][0]['metrics'][0];assert r.comparable(d,m,d,m)
    other=copy.deepcopy(m);other['tool_version']='2';assert not r.comparable(d,m,d,other)
    store.ingest(r.canonical(d),tmp_path,allow_fixture=True);d['updated_at']='2026-11-18T07:00:00Z';m['value']=1
    assert store.ingest(r.canonical(d),tmp_path,allow_fixture=True)['state']=='quarantine'

@pytest.fixture
def portal(tmp_path,monkeypatch):
    monkeypatch.setenv('PORTAL_USER','fixture');monkeypatch.setenv('PORTAL_PASSWORD_SHA256',hashlib.sha256(b'fixture-only').hexdigest())
    spec=importlib.util.spec_from_file_location('rea_test_portal',Path(__file__).parents[1]/'deploy/human_portal/portal.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    m.REA_DIR=tmp_path/'current';m.REA_DIR.mkdir();(m.REA_DIR/'index.html').write_text('REA fixture');(m.REA_DIR/'assets').mkdir()
    m.PERF_DIR=tmp_path/'performance';m.PERF_DIR.mkdir();(m.PERF_DIR/'index.html').write_text('performance unchanged')
    server=ThreadingHTTPServer(('127.0.0.1',0),m.Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    yield m,'http://127.0.0.1:'+str(server.server_port)
    server.shutdown();server.server_close();thread.join()

def test_portal_auth_routes_and_headers(portal):
    m,url=portal
    with pytest.raises(urllib.error.HTTPError) as exc:urllib.request.urlopen(url+'/rea/')
    assert exc.value.code==401
    def get(path):return urllib.request.urlopen(urllib.request.Request(url+path,headers={'Authorization':'Basic '+base64.b64encode(b'fixture:fixture-only').decode()}))
    with get('/rea/') as res:assert res.read()==b'REA fixture' and "default-src 'none'" in res.headers['Content-Security-Policy']
    with get('/performance/') as res:assert res.read()==b'performance unchanged'
    with get('/') as res:assert b'/rea/' in res.read()
    for path in ['/rea/../secret','/rea/%2e%2e/secret','/rea/assets/evil.svg','/rea/assets/a.png']:
        with pytest.raises(urllib.error.HTTPError) as exc:get(path)
        assert exc.value.code==404

def test_portal_symlink(portal,tmp_path):
    m,url=portal;f=tmp_path/'secret';f.write_text('private');(m.REA_DIR/('assets/'+'a'*64+'.png')).symlink_to(f)
    req=urllib.request.Request(url+'/rea/assets/'+'a'*64+'.png',headers={'Authorization':'Basic '+base64.b64encode(b'fixture:fixture-only').decode()})
    with pytest.raises(urllib.error.HTTPError) as exc:urllib.request.urlopen(req)
    assert exc.value.code==404

def test_canonical_dedup_and_raw_receipts(report,store,tmp_path):
    assert store.ingest(json.dumps(report,indent=4).encode(),tmp_path,allow_fixture=True)['state']=='imported'
    assert store.ingest(r.canonical(report),tmp_path,allow_fixture=True)['state']=='duplicate'
    with store.connect() as c:
        assert c.execute('select count(*) from reports').fetchone()[0]==1
        assert c.execute('select count(distinct raw_hash) from receipts').fetchone()[0]==2

def test_immutable_blob_tamper(store):
    h=store.blob(b'original');p=store.blobs/h;p.chmod(0o600);p.write_bytes(b'changed')
    with pytest.raises(ValueError):store.blob(b'original')

def test_native_over_backfill(report,store,tmp_path):
    report['provenance']['creation_mode']='native'
    assert store.ingest(r.canonical(report),tmp_path)['state']=='imported'
    report['provenance']['creation_mode']='plannotator_backfill';report['updated_at']='2026-11-18T07:00:00Z'
    assert store.ingest(r.canonical(report),tmp_path)['state']=='quarantine'
    assert len(store.model()['reports'])==1

def test_paginated_interleaved_same_names(store,tmp_path):
    for mid in ['message-run-a','message-run-b']:
        s=snapshot(tmp_path,[{'id':mid,'body':'same display name; distinct observation'}])
        r.backfill(s,store,dry_run=False)
    assert len(store.model()['observations'])==2
    assert store.model()['scans'][-1]['watermark_message_id']=='message-run-b'

def test_log_export_does_not_publish_arbitrary_strings():
    data={'password':'do-not-publish','numPassedTests':12,'nested':{'p95_ms':15,'private':'secret'}}
    numbers=r.log_numbers(data)
    assert {x['json_pointer'] for x in numbers}=={'/numPassedTests','/nested/p95_ms'}
    assert 'do-not-publish' not in json.dumps(numbers)

@pytest.mark.parametrize('data',[b'<html>untrusted</html>',b'<svg onload="alert(1)">',b'PK\x03\x04bad-zip'])
def test_untrusted_formats_are_not_media(data):
    with pytest.raises(ValueError):r.media_suffix(data)

def test_raib_source_read_only_verification(report,tmp_path):
    root=tmp_path/'raib';raw=b'fixture original';h=r.digest(raw);p=root/'objects/sha256'/h[:2]/h;p.parent.mkdir(parents=True);p.write_bytes(raw)
    report['source_artifacts'][0].update(sha256=h,raib_cas_id='object://sha256/'+h)
    store=r.Store(tmp_path/'store',root)
    assert store.ingest(r.canonical(report),tmp_path,allow_fixture=True)['state']=='imported'
    assert store.model()['reports'][0]['assets']['source:0']['verification']=='verified_read_only_cas'
    assert p.read_bytes()==raw
    p.write_bytes(b'corrupted')
    assert store.ingest(r.canonical(report),tmp_path,allow_fixture=True)['state']=='quarantine'

def test_missing_tool_provenance_is_not_invented(report,store,tmp_path):
    report['execution']['rea_invocations']=[{'tool':'fixture','timestamp':report['created_at'],'input_reference':'fixture','output_evidence_id':'absent','status':'success'}]
    assert store.ingest(r.canonical(report),tmp_path,allow_fixture=True)['state']=='quarantine'

def test_absolute_producer_paths_are_bound_to_approved_root(report,store,tmp_path):
    d=metric_report(report,tmp_path);d['evidence']['metric']['uri']=str(tmp_path/'metric.json')
    assert store.ingest(r.canonical(d),tmp_path,allow_fixture=True)['state']=='imported'
    d['evidence']['metric']['uri']='/etc/passwd'
    assert store.ingest(r.canonical(d),tmp_path,allow_fixture=True)['state']=='quarantine'

def test_backfilled_native_report_has_reconstructed_authority(report,store,tmp_path):
    report['provenance']['creation_mode']='native';p=tmp_path/'report.json';p.write_bytes(r.canonical(report));snap=snapshot(tmp_path,[{'id':'native-attachment','attachments':[{'path':'report.json'}]}])
    r.backfill(snap,store,[tmp_path],dry_run=False)
    assert store.model()['reports'][0]['authority_mode']=='plannotator_backfill'
    assert store.model()['reports'][0]['report']['provenance']['creation_mode']=='native'

def test_published_event_prefix_is_verified_without_rewriting_history(store,tmp_path):
    original=r.canonical(event())+b'\n';extended=original+r.canonical(event(1,'fixture-event-second','run_finished'))+b'\n'
    p=tmp_path/'events.jsonl';p.write_bytes(extended);snap=snapshot(tmp_path,[{'id':'event-message','attachments':[{'path':'events.jsonl','sent_sha256':r.digest(original)}]}])
    result=r.backfill(snap,store,[tmp_path],dry_run=False)
    assert result['verified_append_only_extensions']==1 and result['conflicts']==0 and result['events_validated']==1
    assert len(store.model()['events'])==1
    r.backfill(snap,store,[tmp_path],dry_run=False)
    assert len(store.model()['observations'])==1
    assert p.read_bytes()==extended

def test_cross_run_target_mismatch_is_not_comparable(report,tmp_path):
    d=metric_report(report,tmp_path);d['execution']['environment']['viewport_config']='fixed';other=copy.deepcopy(d);other['target_reference']['reference_ids']=['different-source']
    m=d['iterations'][0]['metrics'][0]
    assert not r.comparable(d,m,other,m)

def test_host_header_is_escaped_in_existing_portal_navigation(portal):
    _,url=portal
    req=urllib.request.Request(url+'/',headers={'Authorization':'Basic '+base64.b64encode(b'fixture:fixture-only').decode(),'Host':'example.invalid"><script>alert(1)</script>'})
    with urllib.request.urlopen(req) as res:
        text=res.read().decode();assert '<script>alert(1)</script>' not in text and '&lt;script&gt;' in text

def test_visual_comparison_uses_explicit_metric_evidence(report,tmp_path):
    d=metric_report(report,tmp_path);d['execution']['environment']['viewport_config']='fixed-view'
    d['evidence'].update({'ref':{'kind':'screenshot','caption':'Source reference desktop viewport','viewport':'desktop'},'first':{'kind':'screenshot','caption':'First candidate','viewport':'desktop'},'best':{'kind':'screenshot','caption':'Best candidate','viewport':'desktop'}})
    first=d['iterations'][0];first['evidence_refs']=['ref','first'];m=first['metrics'][0];m.update(metric_id='visual.ssim.desktop',value=.2,evidence_refs=['ref','first'])
    second=copy.deepcopy(first);second.update(index=1,iteration_id='second');second['metrics'][0].update(value=.8,evidence_refs=['ref','best']);d['iterations'].append(second)
    assets={('reporthash',key):key+'.png' for key in ('ref','first','best')}
    text=r.visual_comparisons(d,'reporthash',assets)
    assert 'Source reference' in text and 'iteration 1 (not an overall acceptance)' in text and 'best.png' in text
    d['execution']['environment'].pop('viewport_config')
    assert 'SSIM-best candidate' not in r.visual_comparisons(d,'reporthash',assets)

def test_changed_attachment_quarantine_is_repeatable_without_duplicates(store,tmp_path):
    (tmp_path/'changed.json').write_text('{"current":true}')
    snap=snapshot(tmp_path,[{'id':'changed-message','attachments':[{'path':'changed.json','sent_sha256':'0'*64}]}])
    for _ in range(2):r.backfill(snap,store,[tmp_path],dry_run=False)
    assert len(store.model()['quarantine'])==1
    assert len(store.model()['observations'])==1
