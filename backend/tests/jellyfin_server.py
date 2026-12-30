"""A small Jellyfin for tests: /System/Info, /Library/VirtualFolders, /Items and /Items/{id}/Refresh, with its API key
checked the way 10.11 does it, every call recorded with its method, path and Authorization header."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

KEY = "0f3c9d2e8b7a4c1d9e6f5a4b3c2d1e0f"
ANIME = "f137a2dd21bbc1b99aa5c0f6bf02a805"
MOVIES = "9d7ad6afe9afa2dab1a2f6e00ad28fa6"


class JellyfinServer:
    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []  # (method, path, Authorization header)
        self.status = {ANIME: "Idle", MOVIES: "Idle"}
        self.answer: int | None = None  # every call answers this status code instead, like 503
        self.sites_answer = True  # False: TMDB and TheTVDB are down, so a show stays not identified
        self.items: dict[str, dict] = {}  # series, seasons and episodes, as GET /Items gives them
        self.titles: dict[str, tuple[int, int, str | None]] = {}  # episode id → what a full refresh finds, None: no site has
        # a title, so its name stays the file's; an episode not in here is never read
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
                url, query = urlsplit(self.path), parse_qs(urlsplit(self.path).query)
                parts = url.path.split("/")
                if method == "GET" and url.path == "/Items":
                    return self._reply(200, {"Items": server.find(query)})
                if method == "POST" and len(parts) == 4 and parts[2] in server.items:
                    server.refresh(parts[2], query)
                    return self._reply(204)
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

    def show(self, series_id: str, name: str, files: dict[str, tuple], known: bool = True) -> None:
        """A show with its episodes: {id: (path, season, number, name)}. One with no season makes a Season Unknown."""
        self.items[series_id] = {"Id": series_id, "Type": "Series", "Name": name, "SeriesId": series_id,
                                 "ProviderIds": {"Tvdb": "1"} if known else {}}
        for item_id, (path, season, number, title) in files.items():
            self.items[item_id] = {"Id": item_id, "Type": "Episode", "Name": title, "SeriesId": series_id, "SeriesName": name,
                                   "Path": path, "ParentIndexNumber": season, "IndexNumber": number, "Etag": "1"}
        if any(f[1] is None for f in files.values()):
            self.items[f"{series_id}-unknown"] = {"Id": f"{series_id}-unknown", "Type": "Season", "Name": "Season Unknown",
                                                  "SeriesId": series_id}

    def find(self, query: dict) -> list[dict]:
        items = list(self.items.values())
        if "Ids" in query:
            return [i for i in items if i["Id"] in query["Ids"][0].split(",")]
        parent = query["ParentId"][0]
        return [i for i in items if i["Type"] == query["IncludeItemTypes"][0] and parent in (ANIME, i["SeriesId"])]

    def refresh(self, item_id: str, query: dict) -> None:
        """A full refresh that replaces everything reads the episode, or every episode of the show. A plain one of the
        show drops its Season Unknown once no episode is left in it."""
        item = self.items[item_id]
        mine = [i for i in self.items.values() if i["Type"] == "Episode" and i["SeriesId"] == item["SeriesId"]]
        if query.get("replaceAllMetadata") == ["true"] and query["metadataRefreshMode"] == ["FullRefresh"]:
            if item["Type"] == "Series" and self.sites_answer:
                item["ProviderIds"] = {"Tvdb": "1"}
            for e in mine if item["Type"] == "Series" else [item]:
                if e["Id"] in self.titles:
                    e["ParentIndexNumber"], e["IndexNumber"], title = self.titles[e["Id"]]
                    e["Name"], e["Etag"] = title or e["Name"], e["Etag"] + "1"  # a new Etag with every save
        elif query["metadataRefreshMode"] == ["FullRefresh"]:  # the numbers come from the file's name, nothing is taken away
            numbers = re.search(r"S(\d+)E(\d+)", item["Path"])
            item["ParentIndexNumber"], item["IndexNumber"] = int(numbers[1]), int(numbers[2])
        if item["Type"] == "Series" and all(e["ParentIndexNumber"] is not None for e in mine):
            self.items.pop(f"{item_id}-unknown", None)

    def full_refreshes(self) -> list[str]:
        return [p.split("/")[2] for m, p, _ in self.calls if m == "POST" and "replaceAllMetadata=true" in p]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def refreshes(self, library_id: str = ANIME) -> int:
        return sum(1 for m, p, _ in self.calls if m == "POST" and p.split("?")[0] == f"/Items/{library_id}/Refresh")

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
