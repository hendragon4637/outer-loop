#!/usr/bin/env python3
import hashlib
import hmac
import os
import json
import re
import html
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER = os.environ["PORTAL_USER"]
PASSWORD_SHA256 = os.environ["PORTAL_PASSWORD_SHA256"]
PORT = int(os.environ.get("PORT", "8080"))
# Factory performance dashboard: static files from a release directory, served read-only behind the same Basic Auth.
PERF_DIR = Path(os.environ.get("PERF_DASHBOARD_DIR", "/opt/aipc/meta-outer-loop-system/outer-loop-home/performance-dashboard/current"))
HTML_CT = "text/html; charset=utf-8"
PERF_FILES = {"/performance/": ("index.html", HTML_CT), "/performance/index.html": ("index.html", HTML_CT),
              "/performance/kpi.json": ("kpi.json", "application/json"), "/performance/manifest.json": ("manifest.json", "application/json")}
REA_DIR = Path(os.environ.get("REA_DASHBOARD_DIR", "/opt/aipc/meta-outer-loop-system/outer-loop-home/rea-dashboard/current"))
REA_TYPES = {".png":"image/png", ".jpg":"image/jpeg", ".webp":"image/webp", ".mp4":"video/mp4", ".webm":"video/webm"}

class Handler(BaseHTTPRequestHandler):
    def _authorized(self):
        import base64
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            user, password = base64.b64decode(header[6:]).decode().split(":", 1)
        except Exception:
            return False
        return hmac.compare_digest(user, USER) and hmac.compare_digest(
            hashlib.sha256(password.encode()).hexdigest(), PASSWORD_SHA256)

    def do_GET(self):
        if self.path == "/health":
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok"); return
        if not self._authorized():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="AI Factory Portal"')
            self.end_headers(); return
        route = self.path.split("?", 1)[0]
        if route == "/rea":
            self.send_response(301); self.send_header("Location", "/rea/"); self.end_headers(); return
        if route.startswith("/rea/"):
            name = route[len("/rea/"):] or "index.html"
            ctype = {"index.html":HTML_CT,"data.json":"application/json","manifest.json":"application/json","status.json":"application/json"}.get(name)
            if re.fullmatch(r"assets/[a-f0-9]{64}\.(png|jpg|webp|mp4|webm)",name):
                ctype = REA_TYPES[Path(name).suffix]
            if not ctype:
                self.send_response(404); self.end_headers(); return
            try:
                base=REA_DIR.resolve(strict=True)
                path=(REA_DIR.parent/"status.json") if name=="status.json" else base/name
                if path.is_symlink() or (name!="status.json" and (base/"assets").is_symlink()):raise OSError("unsafe asset")
                if name!="status.json":path.resolve(strict=True).relative_to(base)
                if path.stat().st_size>16*1024*1024:raise OSError("asset too large")
                data=path.read_bytes()
            except (OSError,ValueError):
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type",ctype); self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store"); self.send_header("X-Frame-Options","DENY");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers(); self.wfile.write(data); return
        if route == "/performance":
            self.send_response(301); self.send_header("Location", "/performance/"); self.end_headers(); return
        if route in PERF_FILES:
            name, ctype = PERF_FILES[route]
            try:
                data = (PERF_DIR / name).read_bytes()
            except OSError:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store"); self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers(); self.wfile.write(data); return
        if self.path == "/artifact":
            record = Path(os.environ["ARTIFACT_RECORD"])
            try:
                data = record.read_bytes()
            except OSError:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data))); self.send_header("Cache-Control","no-store")
            self.end_headers(); self.wfile.write(data); return
        host = os.environ.get("PUBLIC_HOST", self.headers.get("Host", "192.168.1.14").split(":")[0])
        links = [
            ("Factory chat", f"http://{host}:3030"),
            ("Factory operations", f"http://{host}:3100"),
            ("Project portal", f"http://{host}:80"),
            ("Artifact evidence", "/artifact"),
            ("Factory performance", "/performance/"),
            ("REA experiments", "/rea/"),
            ("OpenMetadata", f"http://{host}:8585"),
            ("Disposable app", f"http://{host}:8099"),
            ("Search", f"http://{host}:8080"),
        ]
        cards = "".join(f'<a href="{html.escape(url,quote=True)}" rel="noreferrer"><strong>{html.escape(name)}</strong><span>{html.escape(url)}</span></a>' for name,url in links)
        body = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>AI Factory Portal</title><style>
body{{font:16px system-ui;background:#111827;color:#f9fafb;margin:0;padding:3rem}}main{{max-width:900px;margin:auto}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:1rem}}a{{display:flex;flex-direction:column;
padding:1.2rem;border:1px solid #374151;border-radius:.8rem;color:#f9fafb;text-decoration:none;background:#1f2937}}
span{{color:#9ca3af;font-size:.8rem;margin-top:.5rem}}.note{{color:#d1d5db}}</style></head>
<body><main><h1>AI Factory</h1><p class="note">Navigation only. Each administrative service keeps its own authentication.</p>
<div class="grid">{cards}</div><p class="note">Canonical source: Git/Gitea · binaries: MinIO · evidence: FIES · data governance: OpenMetadata.</p>
</main></body></html>"""
        data = body.encode()
        self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Length",str(len(data))); self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY"); self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers(); self.wfile.write(data)

if __name__ == "__main__":
    ThreadingHTTPServer((os.environ.get("BIND_HOST", "127.0.0.1"), PORT), Handler).serve_forever()
