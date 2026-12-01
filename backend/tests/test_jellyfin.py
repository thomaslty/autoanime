"""Jellyfin: the library list, the test call and the one-library reload, with the key only ever in a header."""
import socket

import pytest

from app.config import get_settings
from app.services import jellyfin
from tests.jellyfin_server import ANIME, KEY, MOVIES, JellyfinServer


@pytest.fixture
def jf(monkeypatch):
    server = JellyfinServer()
    monkeypatch.setattr(get_settings(), "jellyfin_url", server.url)
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", KEY)
    yield server
    server.close()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_the_key_goes_in_the_header_never_the_address(jf):
    await jellyfin.refresh_library(ANIME)
    assert jf.calls == [("POST", f"/Items/{ANIME}/Refresh", f'MediaBrowser Token="{KEY}"')]
    assert KEY not in jf.calls[0][1]


async def test_server_info_gives_the_name_and_version(jf):
    assert await jellyfin.server_info() == {"serverName": "autoanime-test", "version": "10.11.8"}


async def test_libraries_give_name_id_and_refresh_status(jf):
    jf.status[ANIME] = "Active"
    assert await jellyfin.libraries() == [
        {"id": ANIME, "name": "Anime", "collectionType": "tvshows", "refreshStatus": "Active"},
        {"id": MOVIES, "name": "Movies", "collectionType": "movies", "refreshStatus": "Idle"}]


async def test_a_refused_key_is_key_rejected(jf, monkeypatch):
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", "wrong")
    with pytest.raises(jellyfin.JellyfinKeyRejected) as e:
        await jellyfin.libraries()
    assert e.value.code == "jellyfin_key_rejected" and e.value.status == 401
    assert "wrong" not in str(e.value) and jf.url not in str(e.value)


async def test_a_library_jellyfin_no_longer_has_is_library_missing(jf):
    with pytest.raises(jellyfin.JellyfinLibraryMissing) as e:
        await jellyfin.refresh_library("0" * 32)
    assert e.value.code == "jellyfin_library_missing" and e.value.status == 404


async def test_no_answer_is_unreachable(jf, monkeypatch):
    jf.answer = 503
    with pytest.raises(jellyfin.JellyfinUnreachable) as e:
        await jellyfin.refresh_library(ANIME)
    assert e.value.code == "jellyfin_unreachable" and e.value.status == 503
    monkeypatch.setattr(get_settings(), "jellyfin_url", f"http://127.0.0.1:{free_port()}")
    with pytest.raises(jellyfin.JellyfinUnreachable) as e:
        await jellyfin.server_info()
    assert e.value.status is None


def test_jellyfin_counts_as_set_only_with_both_address_and_key(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "jellyfin_url", "http://jellyfin:8096")
    monkeypatch.setattr(s, "jellyfin_api_key", "")
    assert not s.jellyfin_configured
    monkeypatch.setattr(s, "jellyfin_api_key", KEY)
    assert s.jellyfin_configured and s.jellyfin_reload_gap_seconds == 30
