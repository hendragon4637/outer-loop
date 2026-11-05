import hashlib,pytest
from outer_loop import capability_infrastructure as c
def test_registry():
 d=c.load_registry(); assert len(d["capabilities"])>=10; assert all(x["invocation_host"]=="claude_desktop" for x in d["capabilities"])
def test_escape(tmp_path):
 (tmp_path/"workspace/demo").mkdir(parents=True); (tmp_path/"secret").write_text("x")
 with pytest.raises(c.CapabilityError,match="outside"): c._safe(tmp_path,"demo","../secret")
def test_lineage(tmp_path):
 (tmp_path/"workspace/demo").mkdir(parents=True); a=c.register_artifact(tmp_path,"demo",b"x",kind="report",source_refs=["git:a"],producer="test"); assert a["artifact_sha256"]==hashlib.sha256(b"x").hexdigest(); assert c.lineage(tmp_path,a["artifact_sha256"])["fies_events"]
def test_failclosed(tmp_path):
 (tmp_path/"workspace/demo").mkdir(parents=True)
 with pytest.raises(c.CapabilityError,match="allowlisted"): c.execute(tmp_path,"demo","semgrep-ce","install",".")
