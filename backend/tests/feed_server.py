"""A real HTTP server on 127.0.0.1 that serves RSS documents in dmhy's format, or a 503."""
import threading
from datetime import datetime, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape


def rss(items: list[tuple]) -> str:
    """Each item: (title, magnet), optionally followed by its published datetime and its dmhy category, like 季度全集."""
    def one(title, magnet, published=None, category=None):
        cat = f"<category><![CDATA[{category}]]></category>" if category else ""
        return (f"<item><title><![CDATA[{title}]]></title><link>http://share.dmhy.org/topics/view/1.html</link>"
                f"<pubDate>{format_datetime(published or datetime.now(timezone.utc))}</pubDate><description><![CDATA[]]></description>"
                f'<enclosure url="{escape(magnet)}" length="1" type="application/x-bittorrent"/><author>test</author>{cat}</item>')
    body = "".join(one(*item) for item in items)
    return f'<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>t</title>{body}</channel></rss>'


class FeedServer:
    def __init__(self):
        self.feeds: dict[str, str] = {}
        self.status: dict[str, int] = {}
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                code = server.status.get(self.path, 200 if self.path in server.feeds else 404)
                self.send_response(code)
                self.send_header("Content-Type", "text/xml; charset=utf-8")
                self.end_headers()
                if code == 200:
                    self.wfile.write(server.feeds[self.path].encode())

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}{path}"

    def close(self):
        self.httpd.shutdown()
