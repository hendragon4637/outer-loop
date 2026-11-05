#!/usr/bin/env python3
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PORT = int(os.environ.get("PORT", "8080"))
VERSION = os.environ.get("APP_VERSION", "v1")
DATA = Path(os.environ.get("DATA_PATH", "/data/state.json"))
DATA.parent.mkdir(parents=True, exist_ok=True)
if not DATA.exists():
    DATA.write_text(json.dumps({"message":"persistent disposable data","revision":0})+"\n")

class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        data=json.dumps(value,sort_keys=True).encode()
        self.send_response(status); self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data))); self.send_header("X-App-Version",VERSION)
        self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=="/health": return self.reply(200,{"status":"ok","version":VERSION})
        if path in ("/","/data"): return self.reply(200,{"version":VERSION,"data":json.loads(DATA.read_text())})
        return self.reply(404,{"error":"not found"})
    def do_POST(self):
        if urlsplit(self.path).path!="/data": return self.reply(404,{"error":"not found"})
        size=int(self.headers.get("Content-Length","0"))
        if size<1 or size>4096: return self.reply(400,{"error":"invalid size"})
        try:
            value=json.loads(self.rfile.read(size))
            if set(value)!={"message"} or not isinstance(value["message"],str) or not (1<=len(value["message"])<=200):
                raise ValueError
            old=json.loads(DATA.read_text())
            new={"message":value["message"],"revision":int(old.get("revision",0))+1}
            temporary=DATA.with_suffix(".tmp"); temporary.write_text(json.dumps(new,sort_keys=True)+"\n")
            os.replace(temporary,DATA)
            return self.reply(200,{"version":VERSION,"data":new})
        except Exception:
            return self.reply(400,{"error":"malformed payload"})

ThreadingHTTPServer((os.environ.get("BIND_HOST", "127.0.0.1"),PORT),Handler).serve_forever()
