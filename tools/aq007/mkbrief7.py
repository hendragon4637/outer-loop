"""AQ-007 brief maker. usage: mkbrief7.py TASKJSON TASK ARM REP PBFILE|- ROOT -> ROOT/briefs/<TASK>_<ARM>_r<REP>.txt. Only the task brief text is used (never checks).
The visual-verification workflow block is IDENTICAL for every arm; playbooks differ only in the appended playbook text."""
import json, sys
tf, tid, arm, rep, pb, root = sys.argv[1:7]
t = {x["id"]: x for x in json.load(open(tf))["tasks"]}[tid]
style = {"1": "minimal, generous whitespace, restrained palette", "2": "dense, utilitarian, compact layout", "3": "warm, friendly, rounded corners"}[rep]
d = f"{root}/run/{tid}_{arm}_r{rep}"
s = (f"Disposable scratch task (lane E experiment AQ-007). Build ONE self-contained file {d}/index.html.\nPage: {t['brief']}\nStyle: {style}\n"
     f"Rules: inline CSS and JS only; no external resources, fonts, images or network; valid HTML5; usable on phone (390px) and desktop (1280px) widths. "
     f"Work only inside {d}/. Do not read, list or write anything outside that directory, except that you may read this brief file and run {root}/tools/render.py.\n\n"
     f"Verification workflow (required): after writing the page, run `python3 {root}/tools/render.py {d}/index.html {d}/shots --dark`, then open {d}/shots/desktop.png and {d}/shots/mobile.png with the Read tool and look at them. "
     f"Exercise the critical interactions from the brief yourself, for example with a short python playwright script (Chrome at /usr/bin/google-chrome, launch with args=['--no-sandbox']) saved as {d}/smoke.py. "
     f"Fix what you find. At most 2 revision rounds, then stop. Do not browse the web.\n")
if pb != "-":
    s += "\nPlaybook to follow:\n" + open(pb).read().strip() + "\n"
s += "\nReturn: file path, sha256 of the file, whether you viewed the screenshots and ran interactions, and a one-line note of any requirement you could not meet."
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from brief_lint import find_unfilled_placeholders  # noqa: E402
_bad = find_unfilled_placeholders(s)
if _bad: sys.exit(f"refusing to write brief with unfilled placeholder(s): {_bad}")
open(f"{root}/briefs/{tid}_{arm}_r{rep}.txt", "w").write(s)
