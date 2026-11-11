#!/usr/bin/env python3
"""AQ-007 Builder-side visual verification helper (NOT the independent scorer).
Usage: python3 render.py PAGE.html OUTDIR [--dark]
Renders the page offline in Chrome at 1280x900 and 390x800 (+390 dark with --dark), saves full-page PNGs, console errors and page errors,
and appends a trace line (time, page sha256, screenshot sha256s, error counts) to OUTDIR/render_trace.jsonl. View the PNGs with the Read tool."""
import sys, os, json, time, hashlib
from playwright.sync_api import sync_playwright
def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()
def main():
    page, out = sys.argv[1], sys.argv[2]; dark = "--dark" in sys.argv; os.makedirs(out, exist_ok=True)
    views = [("desktop", 1280, 900, "light"), ("mobile", 390, 800, "light")] + ([("mobile_dark", 390, 800, "dark")] if dark else [])
    rec = {"t": time.time(), "page": os.path.abspath(page), "page_sha256": sha(page), "views": {}}
    with sync_playwright() as pw:
        br = pw.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        for name, w, h, cs in views:
            ctx = br.new_context(viewport={"width": w, "height": h}, color_scheme=cs); p = ctx.new_page(); errs = []
            p.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); p.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            p.route("**/*", lambda r: r.abort() if r.request.url.startswith("http") else r.continue_())
            p.goto("file://" + os.path.abspath(page)); p.wait_for_timeout(300)
            png = os.path.join(out, f"{name}.png"); p.screenshot(path=png, full_page=True)
            rec["views"][name] = {"png": png, "png_sha256": sha(png), "errors": errs[:5], "hscroll": p.evaluate("document.documentElement.scrollWidth>window.innerWidth+1")}
            ctx.close()
        br.close()
    open(os.path.join(out, "render_trace.jsonl"), "a").write(json.dumps(rec) + "\n"); print(json.dumps({k: [v["png"], v["errors"], v["hscroll"]] for k, v in rec["views"].items()}))
main()
