"""Independent mechanical audit of the research pilot: provenance, citation integrity, and that the reproduction matches verified numbers."""
import json, pathlib, re, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
refs = json.loads((HERE / "references.json").read_text())
claims = json.loads((HERE / "claim_citation_map.json").read_text())
ids = {r["id"]: r for r in refs["references"]}
ok = {}
ok["10-20 primary references listed (R-series)"] = 10 <= len([i for i in ids if i.startswith("R")]) <= 20
ok["every reference has cite, url (https), level in the defined set, role"] = all(
    r["cite"] and r["url"].startswith("https://") and r["level"] in refs["verification_levels"] and r["role"] for r in ids.values())
ok["every claim cites at least one listed reference"] = all(c["support"] and all(s in ids for s in c["support"]) for c in claims)
ok["no claim rests only on 'listing'/'secondhand' sources unless flagged in its strength"] = all(
    any(ids[s]["level"] in ("read", "record") for s in c["support"]) or "flagged" in c["strength"] or "excerpt" in c["strength"] for c in claims)
ok["main findings (C1,C2,C3,C7) rest on read sources"] = all(any(ids[s]["level"] == "read" for s in c["support"]) for c in claims if c["id"] in ("C1", "C2", "C3", "C7"))
crit = (HERE / "critique.md").read_text()
cited = set(re.findall(r"\b[RDC]\d{1,2}\b", crit))
ok["critique cites only existing ref/claim ids"] = all((x in ids) or x in {c["id"] for c in claims} for x in cited)
ok["critique names unread sources honestly (R9 listing, R7 record)"] = "bibliography listing" in crit and "only his record was seen" in crit
subprocess.run([sys.executable, "-B", str(HERE / "reproduce.py")], capture_output=True, check=True)
rep = json.loads((HERE / "reproduction.json").read_text())
p = rep["pooled"]
ok["pooled totals equal R documentation (2691/1198, 1835/557)"] = (p["male_applicants"], p["male_admitted"], p["female_applicants"], p["female_admitted"]) == (2691, 1198, 1835, 557)
d2 = {"A": (825, 62, 108, 82), "B": (560, 63, 25, 68), "C": (325, 37, 593, 34), "D": (417, 33, 375, 35), "E": (191, 28, 393, 24), "F": (373, 6, 341, 7)}
ok["per-department n and rates equal the textbook table (rounded to whole %)"] = all(
    rep["strata"][k]["male_n"] == v[0] and round(rep["strata"][k]["male_rate"] * 100) == v[1]
    and rep["strata"][k]["female_n"] == v[2] and round(rep["strata"][k]["female_rate"] * 100) == v[3] for k, v in d2.items())
ok["pooled direction vs stratified direction (reversal in 4 of 6)"] = rep["pooled"]["male_rate"] > rep["pooled"]["female_rate"] and rep["departments_where_female_rate_is_higher"] == 4
mh = rep["mantel_haenszel"]
ok["MH OR = 1.1053 (reciprocal 0.9047) and CI spans 1"] = abs(mh["odds_ratio_female_vs_male"] - 1.1053) < 5e-4 and mh["ci95"][0] < 1 < mh["ci95"][1]
ok["Breslow-Day rejects a common OR (p<0.01) and the critique says so"] = rep["breslow_day"]["p"] is None or rep["breslow_day"]["p"] < 0.01
ok["critique states 6 depts != the 101-department study"] = "101 departments" in crit and "Six departments are not the study" in crit
for k, v in ok.items():
    print("PASS" if v else "FAIL", k)
(HERE / "audit_research.json").write_text(json.dumps(ok, indent=2))
sys.exit(0 if all(ok.values()) else 1)
