"""Sign-in routes (/api/auth/*) and `guard`, which every other router runs first: with sign-in on, no session is 401, a
change from another site is 403, and a user may call only USER_ROUTES."""
import ipaddress
import logging
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.shapes import ApiError
from app.config import get_settings
from app.db import SessionLocal, get_session
from app.models import Language
from app.services import auth, settings_row

router = APIRouter(prefix="/api/auth")
log = logging.getLogger(__name__)

SESSION_COOKIE = "autoanime_session"
SIGNIN_COOKIE = "autoanime_signin"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# (method, route path) a user may call; the admin may call every route.
USER_ROUTES = {
    ("GET", "/api/schedule/seasons"), ("GET", "/api/schedule/{key}"), ("GET", "/api/tmdb/search"),
    ("GET", "/api/images/{site}/{path:path}"), ("GET", "/api/events"),
    ("GET", "/api/requests"), ("POST", "/api/requests"),
}


def _secure() -> bool:
    return get_settings().public_url.startswith("https://")


def same_origin(request: Request) -> bool:
    public = urlsplit(get_settings().public_url)
    return request.headers.get("origin") == f"{public.scheme}://{public.netloc}"


def home_network(request: Request) -> bool:
    """The browser came straight from the home network by an address other than PUBLIC_URL, like
    http://192.168.1.202:3000: the admin, with no sign-in. A request through a proxy (X-Forwarded-For) never is."""
    try:
        private = ipaddress.ip_address(request.client.host).is_private
    except (AttributeError, ValueError):
        return False
    return (private and "x-forwarded-for" not in request.headers
            and request.url.hostname != urlsplit(get_settings().public_url).hostname)


async def guard(request: Request) -> None:
    """Runs before every route of the guarded routers. Opens its own short session, so a long answer like the event
    stream holds no database connection."""
    env = get_settings()
    if not env.signin_enabled or request.url.path == "/api/health" or home_network(request):
        return
    async with SessionLocal() as session:
        user = await auth.user_of(session, request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise ApiError("unauthorized", 401)
    if request.method not in SAFE_METHODS and not same_origin(request):
        raise ApiError("forbidden", 403)
    route = request.scope.get("route")
    method = "GET" if request.method == "HEAD" else request.method
    if user.app_user_role_code != "admin" and (method, getattr(route, "path", "")) not in USER_ROUTES:
        raise ApiError("forbidden", 403)
    request.state.user = user


def current_user(request: Request):
    """The signed-in person the guard found; None with sign-in off."""
    return getattr(request.state, "user", None)


def me_json(setting, user, signin: bool = True) -> dict:
    return {
        "signinEnabled": get_settings().signin_enabled and signin,
        "user": {"name": user.name, "email": user.email, "role": user.app_user_role_code} if user else None,
        "language": (user and user.ui_language_code) or setting.ui_language_code,
        "titleLanguage": (user and user.title_language_code) or setting.title_language_code,
    }


@router.get("/me")
async def me(request: Request, session: AsyncSession = Depends(get_session)):
    signin = get_settings().signin_enabled and not home_network(request)
    user = await auth.user_of(session, request.cookies.get(SESSION_COOKIE)) if signin else None
    return me_json(await settings_row.load(session), user, signin)


@router.patch("/me")
async def update_me(patch: dict, request: Request, session: AsyncSession = Depends(get_session)):
    """A person's own Language and Title language; null goes back to the app's."""
    user = await auth.user_of(session, request.cookies.get(SESSION_COOKIE)) if get_settings().signin_enabled else None
    if user is None:
        raise ApiError("unauthorized", 401)
    if not same_origin(request):
        raise ApiError("forbidden", 403)
    codes = set((await session.scalars(select(Language.code))).all())
    for key, column in (("language", "ui_language_code"), ("titleLanguage", "title_language_code")):
        if key in patch:
            if patch[key] is not None and patch[key] not in codes:
                raise ApiError("invalid_request", 400, errors=[f"{key} is not a language"])
            setattr(user, column, patch[key])
    await session.commit()
    log.info("%s set their language to %s, titles in %s", user.name, user.ui_language_code, user.title_language_code)
    return me_json(await settings_row.load(session), user)


@router.get("/signin")
async def signin(next_path: str = Query("/", alias="next")):
    """The Sign in button: off to Authentik with a short-lived cookie that carries the state and the PKCE verifier."""
    if not get_settings().signin_enabled:
        return RedirectResponse(auth.safe_next(next_path), 302)
    try:
        url, cookie = await auth.signin_url(next_path)
    except auth.SigninFailed:
        return RedirectResponse(f"/signin?error=signin_failed&next={quote(auth.safe_next(next_path), safe='')}", 302)
    r = RedirectResponse(url, 302)
    r.set_cookie(SIGNIN_COOKIE, cookie, max_age=auth.SIGNIN_MINUTES * 60, path="/api/auth", httponly=True, samesite="lax",
                 secure=_secure())
    return r


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = "",
                   session: AsyncSession = Depends(get_session)):
    """Authentik sends the browser back here with a code (or an error)."""
    cookie = request.cookies.get(SIGNIN_COOKIE)
    back = quote(auth.next_of(cookie), safe="")
    try:
        if error or not code:
            log.warning("sign-in: Authentik came back with %s", error or "no code")
            raise auth.SigninFailed(error or "no code")
        token, next_path = await auth.finish(session, code, state, cookie)
    except auth.NoAccess:
        r = RedirectResponse(f"/signin?error=no_access&next={back}", 302)
    except auth.SigninFailed:
        r = RedirectResponse(f"/signin?error=signin_failed&next={back}", 302)
    else:
        r = RedirectResponse(next_path, 302)
        r.set_cookie(SESSION_COOKIE, token, max_age=auth.SESSION_DAYS * 86400, path="/", httponly=True, samesite="lax",
                     secure=_secure())
    r.delete_cookie(SIGNIN_COOKIE, path="/api/auth")
    return r


@router.post("/signout")
async def signout(request: Request, session: AsyncSession = Depends(get_session)):
    """Ends this browser's session in AutoAnime; Authentik's own session stays."""
    if get_settings().signin_enabled and not same_origin(request):
        raise ApiError("forbidden", 403)
    await auth.end(session, request.cookies.get(SESSION_COOKIE))
    r = JSONResponse({})
    r.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax", secure=_secure())
    return r
