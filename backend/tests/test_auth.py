"""Sign-in through Authentik (OIDC): the settings, the round trip against a fake Authentik, the guard on every route."""
import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.config import Settings, get_settings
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
