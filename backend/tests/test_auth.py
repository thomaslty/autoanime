"""Sign-in through Authentik (OIDC): the settings, the round trip against a fake Authentik, the guard on every route."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select, update

from app import queue

from app.config import Settings, get_settings
from app.main import create_app
from app.models import AppUser, AppUserSession
from app.services import auth
from tests.oidc_server import ADMIN, CLIENT_ID, CLIENT_SECRET, GUEST, USER, OidcServer


def test_settings_with_no_issuer_leave_sign_in_off():
    s = Settings(_env_file=None)
    assert s.signin_enabled is False
    assert s.signin_missing() == []


def test_settings_with_an_issuer_and_no_client_secret_name_what_is_missing():
    s = Settings(_env_file=None, oidc_issuer="http://authentik.localhost:9000/application/o/autoanime/", oidc_client_id="autoanime",
                 public_url="http://localhost:3000")
    assert s.signin_enabled is True
    assert s.signin_missing() == ["OIDC_CLIENT_SECRET"]
    assert s.oidc_admin_group == "autoanime-admins" and s.oidc_user_group == "autoanime-users"


# ── the round trip against a fake Authentik (services/auth.py) ──────────────────────────────────────────────────────


@pytest.fixture
def oidc(monkeypatch):
    server = OidcServer()
    s = get_settings()
    monkeypatch.setattr(s, "oidc_issuer", server.issuer)
    monkeypatch.setattr(s, "oidc_client_id", CLIENT_ID)
    monkeypatch.setattr(s, "oidc_client_secret", CLIENT_SECRET)
    monkeypatch.setattr(s, "public_url", "http://test")
    yield server
    server.close()


async def round_trip(session, oidc, person, next_path="/"):
    url, cookie = await auth.signin_url(next_path)
    back = oidc.authorize(url, person)
    return await auth.finish(session, back["code"], back["state"], cookie)


async def test_service_signs_in_an_admin_from_the_admin_group(session, oidc):
    token, next_path = await round_trip(session, oidc, ADMIN, "/anime/12")
    user = await auth.user_of(session, token)
    assert (user.name, user.email, user.app_user_role_code, next_path) == ("Kenji Mori", "kenji@example.com", "admin", "/anime/12")


async def test_service_signs_in_a_user_from_the_user_group(session, oidc):
    token, _ = await round_trip(session, oidc, USER)
    user = await auth.user_of(session, token)
    assert (user.name, user.email, user.app_user_role_code) == ("Ling Chen", None, "user")


async def test_service_keeps_a_person_s_language_on_the_next_sign_in(session, oidc):
    token, _ = await round_trip(session, oidc, USER)
    await session.execute(update(AppUser).values(ui_language_code="zh-TW"))
    await session.commit()
    await round_trip(session, oidc, {**USER, "name": "Ling C."})
    users = (await session.scalars(select(AppUser).execution_options(populate_existing=True))).all()
    assert [(u.name, u.ui_language_code) for u in users] == [("Ling C.", "zh-TW")]


async def test_service_refuses_a_person_in_neither_group(session, oidc):
    with pytest.raises(auth.NoAccess):
        await round_trip(session, oidc, GUEST)
    assert (await session.scalars(select(AppUser))).all() == []


async def test_service_refuses_a_state_that_is_not_the_cookie_s(session, oidc):
    url, cookie = await auth.signin_url("/")
    back = oidc.authorize(url, ADMIN)
    with pytest.raises(auth.SigninFailed):
        await auth.finish(session, back["code"], "someone-elses-state", cookie)
    with pytest.raises(auth.SigninFailed):
        await auth.finish(session, back["code"], back["state"], None)
    assert not [c for c in oidc.calls if c[1] == "/application/o/token/"]


async def test_service_sends_the_pkce_verifier_and_client_secret_to_the_token_call(session, oidc):
    await round_trip(session, oidc, ADMIN)
    form = [c[2] for c in oidc.calls if c[1] == "/application/o/token/"][0]
    assert form["client_secret"] == CLIENT_SECRET and form["redirect_uri"] == "http://test/api/auth/callback"
    assert len(form["code_verifier"]) >= 43


async def test_service_fails_when_authentik_answers_an_error(session, oidc):
    url, cookie = await auth.signin_url("/")
    back = oidc.authorize(url, ADMIN)
    oidc.answer = 503
    with pytest.raises(auth.SigninFailed):
        await auth.finish(session, back["code"], back["state"], cookie)


async def test_service_keeps_only_the_hash_of_the_session_token(session, oidc):
    token, _ = await round_trip(session, oidc, ADMIN)
    stored = (await session.scalars(select(AppUserSession.token_hash))).all()
    assert stored == [hashlib.sha256(token.encode()).hexdigest()] and token not in stored


async def test_service_forgets_a_session_after_7_days(session, oidc):
    token, _ = await round_trip(session, oidc, ADMIN)
    await session.execute(update(AppUserSession).values(expires_time=datetime.now(timezone.utc) - timedelta(seconds=1)))
    await session.commit()
    assert await auth.user_of(session, token) is None
    await round_trip(session, oidc, USER)
    assert len((await session.scalars(select(AppUserSession))).all()) == 1


def test_service_next_only_goes_to_a_path_on_this_site():
    assert [auth.safe_next(v) for v in ("/anime/12?season=2", "//evil.example", "https://evil.example", "/\\evil", None, "/signin")] == [
        "/anime/12?season=2", "/", "/", "/", "/", "/"]



# ── the routes and the guard (api/auth.py, main.py) ─────────────────────────────────────────────────────────────────

@pytest.fixture
async def api():
    async with queue.proc_app.open_async():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test",
                                     headers={"Origin": "http://test"}) as client:
            yield client


async def sign_in(api, oidc, person, next_path="/"):
    """The browser's round trip: AutoAnime → Authentik (the person signs in) → AutoAnime's callback."""
    r = await api.get("/api/auth/signin", params={"next": next_path})
    assert r.status_code == 302, r.text
    return await api.get("/api/auth/callback", params=oidc.authorize(r.headers["location"], person))


async def test_with_sign_in_off_every_route_answers_as_today(api):
    assert (await api.get("/api/anime")).status_code == 200
    assert (await api.get("/api/auth/me")).json() == {"signinEnabled": False, "user": None, "language": "en", "titleLanguage": "zh-TW"}
    assert (await api.patch("/api/settings", json={"lateNight": "next_day"}, headers={"Origin": ""})).status_code == 200


async def test_with_no_session_api_events_and_images_answer_401(api, oidc):
    for path in ("/api/anime", "/api/events", "/api/images/bangumi/cover/l/52/fe/418229_gcFij.jpg", "/api/settings"):
        r = await api.get(path)
        assert (r.status_code, r.json()) == (401, {"code": "unauthorized", "detail": {}}), path
    assert (await api.get("/api/auth/me")).json() == {"signinEnabled": True, "user": None, "language": "en", "titleLanguage": "zh-TW"}


async def test_the_home_network_address_opens_as_the_admin_with_no_sign_in(oidc):
    """A phone at home (192.168.1.20) opens http://192.168.1.202:3000: the admin, no sign-in. The same phone on the public
    address, someone on the internet typing the home address, or a request through a proxy still needs sign-in."""
    async def call(client_ip, base_url, headers=None):
        transport = httpx.ASGITransport(app=create_app(), client=(client_ip, 51000))
        async with httpx.AsyncClient(transport=transport, base_url=base_url, headers=headers or {}) as client:
            return (await client.get("/api/anime")).status_code, (await client.get("/api/auth/me")).json()["signinEnabled"], \
                (await client.patch("/api/settings", json={"lateNight": "next_day"})).status_code

    async with queue.proc_app.open_async():
        assert await call("192.168.1.20", "http://192.168.1.202:3000") == (200, False, 200)
        assert await call("192.168.1.20", "http://test") == (401, True, 401)
        assert await call("1.2.3.4", "http://192.168.1.202:3000") == (401, True, 401)
        assert await call("192.168.1.20", "http://192.168.1.202:3000", {"X-Forwarded-For": "1.2.3.4"}) == (401, True, 401)


async def test_health_stays_open(api, oidc):
    assert (await api.get("/api/health")).status_code == 200


async def test_the_round_trip_sets_a_cookie_and_me_shows_the_admin(api, oidc):
    r = await sign_in(api, oidc, ADMIN, "/anime/12")
    assert (r.status_code, r.headers["location"]) == (302, "/anime/12")
    cookie = [c for c in r.headers.get_list("set-cookie") if c.startswith("autoanime_session=")][0]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie and "Max-Age=604800" in cookie
    assert "Secure" not in cookie
    me = (await api.get("/api/auth/me")).json()
    assert me["user"] == {"name": "Kenji Mori", "email": "kenji@example.com", "role": "admin"}
    assert (await api.get("/api/anime")).status_code == 200


async def test_authentik_s_error_and_a_person_in_no_group_go_back_to_the_sign_in_page(api, oidc):
    r = await api.get("/api/auth/callback", params={"error": "access_denied", "state": "x"})
    assert (r.status_code, r.headers["location"]) == (302, "/signin?error=signin_failed&next=%2F")
    r = await sign_in(api, oidc, GUEST, "/anime/12")
    assert (r.status_code, r.headers["location"]) == (302, "/signin?error=no_access&next=%2Fanime%2F12")
    assert (await api.get("/api/anime")).status_code == 401


async def test_a_user_reads_the_schedule_but_gets_403_on_the_library_and_settings(api, oidc):
    await sign_in(api, oidc, USER)
    assert (await api.get("/api/schedule/seasons")).status_code == 200
    for method, path in (("GET", "/api/anime"), ("GET", "/api/settings"), ("GET", "/api/system/status"),
                         ("POST", "/api/downloads/1/pause"), ("POST", "/api/anime/add")):
        r = await api.request(method, path, json={})
        assert (r.status_code, r.json()["code"]) == (403, "forbidden"), path


async def test_a_user_sets_their_own_language_and_the_admin_s_stays(api, oidc):
    await sign_in(api, oidc, USER)
    r = await api.patch("/api/auth/me", json={"language": "zh-TW", "titleLanguage": "ja"})
    assert (r.json()["language"], r.json()["titleLanguage"]) == ("zh-TW", "ja")
    assert (await api.patch("/api/auth/me", json={"language": "xx"})).status_code == 400
    api.cookies.clear()
    await sign_in(api, oidc, ADMIN)
    assert ((await api.get("/api/auth/me")).json()["language"]) == "en"


async def test_a_change_from_another_origin_gets_403(api, oidc):
    await sign_in(api, oidc, ADMIN)
    for origin in ("https://evil.example", ""):
        r = await api.patch("/api/settings", json={"lateNight": "next_day"}, headers={"Origin": origin})
        assert r.status_code == 403, origin
    assert (await api.patch("/api/settings", json={"lateNight": "next_day"})).status_code == 200


async def test_sign_out_ends_the_session_for_a_copied_cookie(api, oidc):
    await sign_in(api, oidc, ADMIN)
    copied = api.cookies["autoanime_session"]
    r = await api.post("/api/auth/signout")
    assert r.status_code == 200 and 'autoanime_session=""' in r.headers["set-cookie"]
    api.cookies.set("autoanime_session", copied)
    assert (await api.get("/api/anime")).status_code == 401


async def test_settings_send_the_signin_block_without_the_secret(api, oidc):
    await sign_in(api, oidc, ADMIN)
    r = await api.get("/api/settings")
    assert r.json()["signin"] == {"enabled": True, "issuer": oidc.issuer, "clientId": CLIENT_ID, "clientSecretSet": True,
                                  "adminGroup": "autoanime-admins", "userGroup": "autoanime-users",
                                  "redirectUrl": "http://test/api/auth/callback"}
    assert CLIENT_SECRET not in r.text


async def test_the_start_stops_when_the_client_secret_is_missing(oidc, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "oidc_client_secret", "")
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    app = create_app()
    with pytest.raises(RuntimeError, match="OIDC_CLIENT_SECRET"):
        async with app.router.lifespan_context(app):
            pass


async def test_a_user_s_event_stream_carries_only_the_request_and_episode_signals_and_the_admin_s_everything():
    from types import SimpleNamespace

    from app.api import system
    from app.events import hub

    async def first_event(role):
        response = await system.events(SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(app_user_role_code=role))))
        stream = response.body_iterator
        assert await anext(stream) == ": connected\n\n"
        hub.publish("settings.updated", {"llm": {"baseUrl": "http://10.0.0.5:11434/v1"}})
        hub.publish("torrent.updated", {"name": "[ANi] 迷宮飯 - 01 [1080P].mp4"})
        hub.publish("request.updated", {"id": 14})
        event = json.loads((await anext(stream)).removeprefix("data: "))
        await stream.aclose()
        return event

    assert await first_event("user") == {"type": "request.updated", "payload": {}}
    assert await first_event("admin") == {"type": "settings.updated", "payload": {"llm": {"baseUrl": "http://10.0.0.5:11434/v1"}}}
