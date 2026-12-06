"""One local server playing the four Schedule sites, from real pages saved on 2026-12-06 (tests/data/schedule/):
bgm.tv (/calendar, /v0/subjects), jsDelivr's bangumi-data (/npm/bangumi-data@0.3/dist/data.json), acgsecrets.hk
(/bangumi/list/, /bangumi/YYYYMM/) and cal.syoboi.jp (/quarter/YYYYqN). Every path it gets is recorded."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DATA = Path(__file__).parent / "data" / "schedule"


def site_of(path: str) -> str:
    if path.startswith(("/calendar", "/v0/")):
        return "bgm_tv"
    if path.startswith("/npm/bangumi-data"):
        return "bangumi_data"
    if path.startswith("/bangumi/"):
        return "acgsecrets"
    if path.startswith("/quarter/"):
        return "syoboi"
    return ""


class SitesServer:
    def __init__(self):
        self.calls: list[str] = []
        self.down: set[str] = set()  # these sites answer 503
        self.mysql: set[str] = {"bgm_tv"}  # these answer bgm.tv's real "Can not connect to MySQL server" page, status 200
        self.files = {
            "/calendar": "bgm-calendar.json",
            "/npm/bangumi-data@0.3/dist/data.json": "bangumi-data.json",
            "/bangumi/list/": "acgsecrets-list.html",
            "/bangumi/202610/": "acgsecrets-202610.html",
            "/quarter/2026q4": "syoboi-2026q4.html",
        }
        calendar = json.loads((DATA / "bgm-calendar.json").read_text())
        # bgm.tv /v0/subjects by (year, month); 2026-10 lists the calendar's shows, for when 2026-10 is no longer the current season
        self.subjects: dict[tuple[int, int], list[dict]] = {(2026, 10): [x for day in calendar for x in day["items"]]}
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, code: int, body: bytes = b"", kind: str = "text/html; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def do_GET(self):
                server.calls.append(self.path)
                url = urlsplit(self.path)
                site = site_of(url.path)
                if site in server.down:
                    return self._reply(503, b"Service Unavailable")
                if site in server.mysql:
                    return self._reply(200, (DATA / "bgm-mysql-error.html").read_bytes())
                if url.path == "/v0/subjects":
                    q = parse_qs(url.query)
                    rows = server.subjects.get((int(q["year"][0]), int(q["month"][0])), [])
                    offset = int(q.get("offset", ["0"])[0])
                    body = {"data": rows[offset:offset + 50], "total": len(rows), "limit": 50, "offset": offset}
                    return self._reply(200, json.dumps(body).encode(), "application/json")
                name = server.files.get(url.path)
                if name is None:
                    return self._reply(404, b"Not Found")
                kind = "application/json" if name.endswith(".json") else "text/html; charset=utf-8"
                return self._reply(200, (DATA / name).read_bytes(), kind)

            do_HEAD = do_GET

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def hits(self, site: str) -> int:
        return sum(1 for p in self.calls if site_of(urlsplit(p).path) == site)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
