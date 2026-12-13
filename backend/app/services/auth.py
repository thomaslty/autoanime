"""Sign-in through Authentik: the OIDC authorization code flow with PKCE, run by the server, the role read from Authentik's
groups, and the sessions kept in app_user_session (only the sha256 of the cookie, never the cookie)."""
import base64
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AppUser, AppUserSession
from app.services import http

log = logging.getLogger(__name__)

SESSION_DAYS = 7
SIGNIN_MINUTES = 10


class SigninFailed(Exception):
    """Authentik's answer could not finish the sign-in: a wrong state, an error from Authentik, a failed call."""


class NoAccess(Exception):
    """The person is in neither Authentik group."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def redirect_uri() -> str:
    return get_settings().public_url.rstrip("/") + "/api/auth/callback"


def safe_next(value: str | None) -> str:
    """A path on this site to go back to after sign-in; anything else, like //evil.example or https://…, is /."""
    if not value or not value.startswith("/") or value.startswith("//") or value.startswith("/\\") or value.startswith("/signin"):
        return "/"
    return value


def role_of(groups: list[str] | None) -> str | None:
    env = get_settings()
    groups = groups or []
    if env.oidc_admin_group in groups:
        return "admin"
    if env.oidc_user_group in groups:
        return "user"
    return None


async def discovery() -> dict:
    """Authentik's address book, read on each sign-in so a changed Authentik never goes stale."""
    issuer = get_settings().oidc_issuer.rstrip("/")
    r = await http.client().get(f"{issuer}/.well-known/openid-configuration")
    r.raise_for_status()
    return r.json()


async def signin_url(next_path: str) -> tuple[str, str]:
    """Authentik's authorize address, and the value of the short-lived cookie that carries state, verifier and next."""
    env = get_settings()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    query = urlencode({
        "response_type": "code", "client_id": env.oidc_client_id, "redirect_uri": redirect_uri(),
        "scope": "openid profile email", "state": state,
        "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"})
    try:
        authorize = (await discovery())["authorization_endpoint"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("sign-in: Authentik's address book did not answer: %s", type(e).__name__)
        raise SigninFailed("discovery") from e
    log.info("sign-in: sent to Authentik")
    return f"{authorize}?{query}", ".".join((state, verifier, _b64(safe_next(next_path).encode())))


def _read_cookie(cookie: str | None) -> tuple[str, str, str]:
    try:
        state, verifier, next_b64 = (cookie or "").split(".")
        next_path = base64.urlsafe_b64decode(next_b64 + "=" * (-len(next_b64) % 4)).decode()
    except ValueError as e:
        raise SigninFailed("no sign-in cookie") from e
    return state, verifier, safe_next(next_path)


def next_of(cookie: str | None) -> str:
    """The page the sign-in started from, read back from its cookie; / when the cookie is missing."""
    try:
        return _read_cookie(cookie)[2]
    except SigninFailed:
        return "/"


async def finish(session: AsyncSession, code: str, state: str, cookie: str | None) -> tuple[str, str]:
    """Authentik came back with a code: trade it for the person, make their session. Returns (session token, next)."""
    expected, verifier, next_path = _read_cookie(cookie)
    if not state or not secrets.compare_digest(state, expected):
        log.warning("sign-in: the state Authentik sent back is not this browser's")
        raise SigninFailed("state")
    env = get_settings()
    try:
        book = await discovery()
        r = await http.client().post(book["token_endpoint"], data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(),
            "client_id": env.oidc_client_id, "client_secret": env.oidc_client_secret, "code_verifier": verifier})
        r.raise_for_status()
        access = r.json()["access_token"]
        r = await http.client().get(book["userinfo_endpoint"], headers={"Authorization": f"Bearer {access}"})
        r.raise_for_status()
        person = r.json()
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("sign-in: Authentik's token or userinfo call failed: %s", type(e).__name__)
        raise SigninFailed("token") from e
    name = person.get("name") or person.get("preferred_username") or person["sub"]
    role = role_of(person.get("groups"))
    if role is None:
        log.info("sign-in: %s is in neither %s nor %s", name, env.oidc_admin_group, env.oidc_user_group)
        raise NoAccess(name)

    now = datetime.now(timezone.utc)
    await session.execute(delete(AppUserSession).where(AppUserSession.expires_time <= now))
    values = {"subject": person["sub"], "name": name, "email": person.get("email") or None, "app_user_role_code": role}
    user_id = await session.scalar(
        insert(AppUser).values(**values)
        .on_conflict_do_update(index_elements=[AppUser.subject], set_={**values, "updated_time": now})
        .returning(AppUser.id))
    token = secrets.token_urlsafe(32)
    session.add(AppUserSession(app_user_id=user_id, token_hash=token_hash(token), expires_time=now + timedelta(days=SESSION_DAYS)))
    await session.commit()
    log.info("sign-in: %s signed in as %s", name, role)
    return token, next_path


async def user_of(session: AsyncSession, token: str | None) -> AppUser | None:
    """The person a session cookie belongs to, or None when it is unknown or older than 7 days."""
    if not token:
        return None
    return await session.scalar(
        select(AppUser).join(AppUserSession, AppUserSession.app_user_id == AppUser.id)
        .where(AppUserSession.token_hash == token_hash(token), AppUserSession.expires_time > datetime.now(timezone.utc)))


async def end(session: AsyncSession, token: str | None) -> None:
    if token:
        await session.execute(delete(AppUserSession).where(AppUserSession.token_hash == token_hash(token)))
        await session.commit()
        log.info("sign-in: signed out")
