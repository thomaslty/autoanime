"""Covers and posters: downloaded once into /data/images, kept as WebP, served by the app."""
import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from PIL import Image

from app.config import get_settings
from app.main import create_app
from app.services import images

COVER = "cover/l/52/fe/418229_gcFij.jpg"
ACG = "img/af/af4edb783166c7ce696d987c718a56f9/f85c1898534579aba21d79c67497d4c15a189bc6125d00ec0b936ad59735b84d.jpg"
POSTER = "w342/o9H7ilP8QoNBTxTOF7ojWbbqbQl.jpg"


def picture(fmt: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (400, 563), (200, 80, 120)).save(out, fmt)
    return out.getvalue()


class ImageServer:
    """Answers JPEG, or WebP when the request accepts it and `webp` is on; counts every request per path."""

    def __init__(self, webp: bool = False):
        self.hits: dict[str, int] = {}
        self.missing: set[str] = set()
        self.jpeg, self.webp = picture("JPEG"), picture("WEBP") if webp else None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                server.hits[self.path] = server.hits.get(self.path, 0) + 1
                if self.path in server.missing:
                    self.send_response(404)
                    self.end_headers()
                    return
                as_webp = server.webp and "image/webp" in self.headers.get("Accept", "")
                self.send_response(200)
                self.send_header("Content-Type", "image/webp" if as_webp else "image/jpeg")
                self.end_headers()
                self.wfile.write(server.webp if as_webp else server.jpeg)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}{path}"

    def total(self) -> int:
        return sum(self.hits.values())

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path / "data")
    return tmp_path / "data"


@pytest.fixture
def sites(monkeypatch):
    server = ImageServer(webp=True)
    monkeypatch.setitem(images.SITES, "bangumi", (images.SITES["bangumi"][0], server.url("/pic/")))
    monkeypatch.setitem(images.SITES, "tmdb", (images.SITES["tmdb"][0], server.url("/t/p/")))
    yield server
    server.close()


@pytest.fixture
async def app_client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        yield client


async def test_a_cover_is_downloaded_once_and_served_as_webp(data, sites, app_client):
    first = await app_client.get(f"/api/images/bangumi/{COVER}")
    again = await app_client.get(f"/api/images/bangumi/{COVER}")
    assert first.status_code == again.status_code == 200
    assert first.headers["content-type"] == "image/webp" and first.content[:4] == b"RIFF" and first.content[8:12] == b"WEBP"
    assert "immutable" in first.headers["cache-control"]
    assert sites.hits == {f"/pic/{COVER}": 1}
    assert (data / "images" / "bangumi" / "cover/l/52/fe/418229_gcFij.webp").read_bytes() == again.content


async def test_a_tmdb_poster_is_asked_for_as_webp_and_kept_as_sent(data, sites, app_client):
    r = await app_client.get(f"/api/images/tmdb/{POSTER}")
    assert r.status_code == 200 and r.content == sites.webp
    assert sites.hits == {f"/t/p/{POSTER}": 1}


@pytest.mark.parametrize("path", [
    "evil/w342/a.jpg", "bangumi/cover/l/52/fe/..%2F..%2F..%2Fetc%2Fpasswd", "tmdb/w342/..%2F..%2Fa.jpg",
    "bangumi/cover/c/52/fe/418229_gcFij.jpg", "tmdb/original/o9H7ilP8QoNBTxTOF7ojWbbqbQl.jpg", "tmdb/w342/a.svg",
])
async def test_a_path_outside_the_two_sites_patterns_is_refused_and_fetches_nothing(data, sites, app_client, path):
    r = await app_client.get(f"/api/images/{path}")
    assert r.status_code == 404 and sites.total() == 0
    assert not (data / "images").exists()


async def test_a_failed_download_is_404_and_saves_nothing(data, sites, app_client):
    sites.missing.add(f"/pic/{COVER}")
    r = await app_client.get(f"/api/images/bangumi/{COVER}")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert not list(data.rglob("*.webp")) and not list(data.rglob("*.partial"))


async def test_something_that_is_not_an_image_is_404_and_saves_nothing(data, sites, app_client):
    sites.jpeg, sites.webp = b"<html>not a picture</html>", None
    r = await app_client.get(f"/api/images/bangumi/{COVER}")
    assert r.status_code == 404
    assert not list(data.rglob("*.webp")) and not list(data.rglob("*.partial"))


def test_addresses_the_screens_get():
    assert images.poster_src(f"https://image.tmdb.org/t/p/{POSTER}") == f"/api/images/tmdb/{POSTER}"
    assert images.poster_src(None) is None and images.poster_src("https://example.com/w342/a.jpg") is None
    assert images.cover_src(COVER) == f"/api/images/bangumi/{COVER}"
    assert images.cover_src(None) is None and images.cover_src("cover/l/../../x.jpg") is None


def test_a_card_sends_the_app_address_and_keeps_the_tmdb_url_in_the_database():
    from app.api.shapes import anime_fields
    from app.models import Anime

    a = Anime(id=1, tmdb_id=283692, name_zh="x", name_original="x", poster_url=f"https://image.tmdb.org/t/p/{POSTER}")
    assert anime_fields(a)["posterUrl"] == f"/api/images/tmdb/{POSTER}"
    assert a.poster_url == f"https://image.tmdb.org/t/p/{POSTER}"


def test_an_acgsecrets_cover_path_is_allowed_and_anything_else_is_not(data):
    assert images.acgsecrets_cover_src(ACG) == f"/api/images/acgsecrets/{ACG}"
    assert images.local_path("acgsecrets", ACG) == data / "images" / "acgsecrets" / ACG.replace(".jpg", ".webp")
    assert images.acgsecrets_cover_src("img/../../etc/passwd.jpg") is None
    assert images.acgsecrets_cover_src(None) is None
    assert images.local_path("acgsecrets", COVER) is None
