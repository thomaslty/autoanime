"""A small 繁化姬 for tests: POST /convert answers like api.zhconvert.org, converting with OpenCC s2t; every call is
recorded, and `answer` makes every call fail with that status, like 503."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from opencc import OpenCC


class ZhconvertServer:
    def __init__(self):
        self.calls: list[dict] = []
        self.answer: int | None = None
        server, s2t = self, OpenCC("s2t")

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                server.calls.append(body)
                if server.answer:
                    self.send_response(server.answer)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = json.dumps({"code": 0, "data": {"converter": body.get("converter"), "text": s2t.convert(body.get("text", ""))},
                                   "msg": "", "revisions": {"build": "dict-test-r1"}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
