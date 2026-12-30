"""A small Jellyfin for tests: /System/Info, /Library/VirtualFolders and /Items/{id}/Refresh, with its API key checked
the way 10.11 does it, every call recorded with its method, path and Authorization header."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "0f3c9d2e8b7a4c1d9e6f5a4b3c2d1e0f"
ANIME = "f137a2dd21bbc1b99aa5c0f6bf02a805"
MOVIES = "9d7ad6afe9afa2dab1a2f6e00ad28fa6"


class JellyfinServer:
    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []  # (method, path, Authorization header)
        self.status = {ANIME: "Idle", MOVIES: "Idle"}
        self.answer: int | None = None  # every call answers this status code instead, like 503
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, code: int, body=None):
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(code)
                if body is not None:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _handle(self, method: str):
                server.calls.append((method, self.path, self.headers.get("Authorization", "")))
                if server.answer:
                    return self._reply(server.answer)
                if self.headers.get("Authorization") != f'MediaBrowser Token="{KEY}"':
                    return self._reply(401)
                if method == "GET" and self.path == "/System/Info":
                    return self._reply(200, {"ServerName": "autoanime-test", "Version": "10.11.8", "Id": "a1b2"})
                if method == "GET" and self.path == "/Library/VirtualFolders":
                    return self._reply(200, [
                        {"Name": "Anime", "ItemId": ANIME, "CollectionType": "tvshows", "Locations": ["/data/anime"],
                         "RefreshStatus": server.status[ANIME], "RefreshProgress": None},
                        {"Name": "Movies", "ItemId": MOVIES, "CollectionType": "movies", "Locations": ["/data/movies"],
                         "RefreshStatus": server.status[MOVIES], "RefreshProgress": None}])
                parts = self.path.split("?")[0].split("/")
                if method == "POST" and len(parts) == 4 and parts[1] == "Items" and parts[3] == "Refresh":
                    return self._reply(204 if parts[2] in server.status else 404)
                return self._reply(404)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def refreshes(self, library_id: str = ANIME) -> int:
        return sum(1 for m, p, _ in self.calls if m == "POST" and p.split("?")[0] == f"/Items/{library_id}/Refresh")

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
