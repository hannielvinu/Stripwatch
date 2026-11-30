"""Run Stripwatch locally: the real API handler + the website, with a JSON-file store.

  python scripts/dev_server.py            # http://localhost:8000
Photo reading needs a model: on AWS it is Amazon Bedrock. Locally set STRIPWATCH_READER=gemini
(and GEMINI_API_KEY) to try the same prompt; everything else (matching, boxes, alerts) is identical.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL = os.path.join(ROOT, ".local")
os.makedirs(LOCAL, exist_ok=True)
if not os.path.exists(os.path.join(LOCAL, "index.json")):
    shutil.copy(os.path.join(ROOT, "data", "index.json"), os.path.join(LOCAL, "index.json"))
    shutil.copy(os.path.join(ROOT, "data", "index.meta.json"), os.path.join(LOCAL, "index.meta.json"))
os.environ.setdefault("STRIPWATCH_LOCAL_DIR", LOCAL)
os.environ.setdefault("STRIPWATCH_INDEX", os.path.join(LOCAL, "index.json"))
sys.path.insert(0, os.path.join(ROOT, "backend", "api"))
import app  # noqa: E402

FRONT = os.path.join(ROOT, "frontend")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=FRONT, **kw)

    def _api(self, method: str):
        u = urlsplit(self.path)
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n).decode() if n else None
        ev = {"rawPath": u.path, "requestContext": {"http": {"method": method}}, "headers": {k.lower(): v for k, v in self.headers.items()},
              "queryStringParameters": dict(parse_qsl(u.query)), "body": body}
        r = app.handler(ev)
        data = r.get("body", "")
        raw = __import__("base64").b64decode(data) if r.get("isBase64Encoded") else data.encode()
        self.send_response(r["statusCode"])
        for k, v in r.get("headers", {}).items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        return super().do_GET()

    def do_POST(self):
        return self._api("POST")

    def do_DELETE(self):
        return self._api("DELETE")

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Stripwatch on http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
