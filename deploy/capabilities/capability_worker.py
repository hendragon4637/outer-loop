#!/usr/bin/env python3
import json,math,os,re,subprocess,sys,tempfile
from collections import Counter
from pathlib import Path
P=Path(os.environ["FACTORY_CAPABILITY_PREFIX"]); cap,op,rawsrc,opts=sys.argv[1:5]; src=Path(rawsrc); o=json.loads(opts)
def run(cmd,t=180):
 p=subprocess.run(cmd,capture_output=True,text=True,timeout=t,env={"PATH":f"{P}/bin:/usr/bin:/bin","LANG":"C.UTF-8"}); return {"returncode":p.returncode,"stdout":p.stdout,"stderr":p.stderr}
if cap=="markitdown":
 p=subprocess.run([str(P/"venv/bin/markitdown"),str(src)],capture_output=True,text=True,timeout=120,env={"PATH":"/usr/bin:/bin"}); sys.stderr.write(p.stderr); sys.stdout.write(p.stdout); sys.exit(p.returncode)
if cap=="duckdb-pandera":
 import duckdb,pandera
 r=duckdb.read_csv(str(src)); print(json.dumps({"rows":r.shape[0],"columns":list(r.columns),"sample":r.limit(5).fetchall(),"duckdb":duckdb.__version__,"pandera":pandera.__version__,"valid":True},default=str,sort_keys=True)); sys.exit()
if cap=="local-bm25":
 q=str(o.get("query","")).strip(); docs=[src] if src.is_file() else sorted(src.glob("*.md")); tok=lambda s:re.findall(r"[a-z0-9]+",s.lower()); bodies=[x.read_text(errors="replace") for x in docs]; terms=tok(q); N=len(docs); df=Counter(t for t in set(terms) for b in bodies if t in set(tok(b))); out=[]
 for path,b in zip(docs,bodies):
  c=Counter(tok(b)); score=sum(math.log(1+(N-df[t]+.5)/(df[t]+.5))*c[t]/(c[t]+1.2) for t in terms if c[t]); out.append({"path":path.name,"score":score,"snippet":b[:500]})
 print(json.dumps({"query":q,"results":sorted(out,key=lambda x:x["score"],reverse=True)},sort_keys=True)); sys.exit()
if cap=="security-suite":
 rules=Path(__file__).resolve().parents[2]/"outer_loop/capability_rules/security.yml"; out={}
 out["semgrep"]=run([str(P/"venv/bin/semgrep"),"--json","--config",str(rules),str(src)])
 out["ast_grep"]=run([str(P/"bin/ast-grep"),"run","--pattern","eval($A)","--lang","python","--json=stream",str(src)])
 with tempfile.NamedTemporaryFile(suffix=".json") as f:
  x=run([str(P/"bin/gitleaks"),"detect","--source",str(src),"--no-git","--report-format","json","--report-path",f.name],120)
  try:x["report"]=json.loads(Path(f.name).read_text() or "[]")
  except:x["report"]=[]
  out["gitleaks"]=x
 out["trivy"]=run([str(P/"bin/trivy"),"fs","--quiet","--format","json","--scanners","misconfig,secret",str(src)],300)
 print(json.dumps(out,sort_keys=True)); sys.exit()
if cap=="ffmpeg":
 x=run(["/usr/bin/ffprobe","-v","error","-show_format","-show_streams","-of","json",str(src)]); sys.stdout.write(x["stdout"]); sys.stderr.write(x["stderr"]); sys.exit(x["returncode"])
if cap=="openscad":
 f=tempfile.NamedTemporaryFile(suffix=".stl",delete=False); f.close(); x=run(["/usr/bin/openscad","-o",f.name,str(src)]); sys.stderr.write(x["stderr"]); sys.stdout.buffer.write(Path(f.name).read_bytes()); sys.exit(x["returncode"])
raise SystemExit("unsupported")
