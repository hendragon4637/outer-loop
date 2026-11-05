#!/usr/bin/env python3
import json, math, os, re, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path

PREFIX = Path(os.environ["FACTORY_CAPABILITY_PREFIX"])
RULES = Path(os.environ["FACTORY_RULES"])
capability, operation, raw_source, raw_options = sys.argv[1:5]
source = Path(raw_source)
options = json.loads(raw_options)

def run(command, timeout=180):
    proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                          env={"PATH": f"{PREFIX}/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/tmp"})
    return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}

if capability == "markitdown" and operation == "convert":
    proc = subprocess.run([str(PREFIX / "venv/bin/markitdown"), str(source)],
                          capture_output=True, text=True, timeout=120,
                          env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/tmp"})
    sys.stderr.write(proc.stderr); sys.stdout.write(proc.stdout); raise SystemExit(proc.returncode)

if capability == "duckdb-pandera" and operation == "profile_csv":
    import duckdb, pandera
    relation = duckdb.read_csv(str(source))
    print(json.dumps({"rows": relation.shape[0], "columns": list(relation.columns),
                      "sample": relation.limit(5).fetchall(), "duckdb": duckdb.__version__,
                      "pandera": pandera.__version__, "valid": bool(relation.columns)},
                     default=str, sort_keys=True))
    raise SystemExit()

if capability == "local-bm25" and operation == "retrieve":
    query = str(options.get("query", "")).strip()
    if not query or len(query) > 1000:
        raise SystemExit("valid query required")
    docs = [source] if source.is_file() else sorted(source.glob("*.md"))
    tokenize = lambda text: re.findall(r"[a-z0-9]+", text.lower())
    bodies = [path.read_text(errors="replace") for path in docs]
    terms = tokenize(query); count = len(docs)
    document_frequency = Counter(term for term in set(terms) for body in bodies if term in set(tokenize(body)))
    results = []
    for path, body in zip(docs, bodies):
        frequencies = Counter(tokenize(body))
        score = sum(math.log(1 + (count - document_frequency[t] + .5) / (document_frequency[t] + .5))
                    * frequencies[t] / (frequencies[t] + 1.2) for t in terms if frequencies[t])
        results.append({"path": path.name, "score": score, "snippet": body[:500]})
    print(json.dumps({"query": query, "results": sorted(results, key=lambda x: x["score"], reverse=True)}, sort_keys=True))
    raise SystemExit()

if capability == "security-suite" and operation == "scan":
    reports = {
        "semgrep": run([str(PREFIX / "venv/bin/semgrep"), "--json", "--config", str(RULES), str(source)]),
        "ast_grep": run([str(PREFIX / "bin/ast-grep"), "run", "--pattern", "eval($A)",
                         "--lang", "python", "--json=stream", str(source)]),
    }
    with tempfile.NamedTemporaryFile(suffix=".json") as report:
        finding = run([str(PREFIX / "bin/gitleaks"), "detect", "--source", str(source),
                       "--no-git", "--report-format", "json", "--report-path", report.name], 120)
        try:
            finding["report"] = json.loads(Path(report.name).read_text() or "[]")
        except (OSError, json.JSONDecodeError):
            finding["report"] = []
        reports["gitleaks"] = finding
    reports["trivy"] = run([str(PREFIX / "bin/trivy"), "fs", "--quiet", "--format", "json",
                            "--scanners", "misconfig,secret", str(source)], 300)
    print(json.dumps(reports, sort_keys=True))
    raise SystemExit()

if capability == "ffmpeg" and operation == "inspect":
    result = run(["/usr/bin/ffprobe", "-v", "error", "-show_format", "-show_streams",
                  "-of", "json", str(source)])
    sys.stdout.write(result["stdout"]); sys.stderr.write(result["stderr"])
    raise SystemExit(result["returncode"])

if capability == "openscad" and operation == "render":
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as stream:
            temporary = Path(stream.name)
        result = run(["/usr/bin/openscad", "-o", str(temporary), str(source)])
        sys.stderr.write(result["stderr"])
        if result["returncode"] == 0:
            sys.stdout.buffer.write(temporary.read_bytes())
        raise SystemExit(result["returncode"])
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

raise SystemExit("unsupported capability operation")
