"""AutoAnime v2: FastAPI app, the Procrastinate worker and the libtorrent engine in one process."""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import logs, queue
from app.api import auth as auth_api
from app.api import collections as collections_api
from app.api import downloads as downloads_api
from app.api import images as images_api
from app.api import library as library_api
from app.api import requests as requests_api
from app.api import schedule, settings, system
from app.bootstrap import upgrade_and_seed
from app.config import get_settings
from app.events import hub
from app.services import downloads, http

log = logging.getLogger("autoanime")
api_log = logging.getLogger("app.api")


def _log_answer(request: Request, status: int, body: dict, exc: Exception) -> None:
    """One line per error answer: 500 and up at WARNING, the rest (your input) at INFO, with the error underneath.
    Never a query string: TMDB's key sits in the address httpx puts in its messages."""
    cause = exc.__cause__ or exc.__context__
    why = f" ({type(cause).__name__}: {http.without_query(str(cause))[:2000]})" if cause else ""
    detail = f" {body['detail']}" if body.get("detail") else ""
    api_log.log(logging.WARNING if status >= 500 else logging.INFO, "%s %s → %d %s%s%s",
                request.method, request.url.path, status, body.get("code"), detail, why)


@asynccontextmanager
async def lifespan(app: FastAPI):
    env = get_settings()
    logs.setup(env)
    if missing := env.signin_missing():
        log.error("Sign-in is on (OIDC_ISSUER is set) but %s %s empty: AutoAnime does not start half open",
                  ", ".join(missing), "is" if len(missing) == 1 else "are")
        raise RuntimeError(f"set {', '.join(missing)} or unset OIDC_ISSUER")
    hub.loop = asyncio.get_running_loop()
    await asyncio.to_thread(upgrade_and_seed)
    worker = None
    async with queue.proc_app.open_async():
        if env.run_migration:
            from app.services import migration
            await migration.start()
        if env.start_engine:
            for d in (env.downloads_dir, env.data_dir):
                d.mkdir(parents=True, exist_ok=True)
            await downloads.start()
        if env.start_worker:
            await queue.retry_stalled_jobs()
            worker = asyncio.create_task(queue.proc_app.run_worker_async(
                queues=queue.QUEUES, concurrency=4, install_signal_handlers=False, name="autoanime"))
        try:
            yield
        finally:
            if worker:
                worker.cancel()
                try:
                    await asyncio.wait_for(worker, timeout=10)
                except (asyncio.CancelledError, TimeoutError, Exception):
                    pass
            if env.start_engine:
                await asyncio.to_thread(downloads.stop)
            if env.run_migration:
                from app.services import migration
                await migration.stop()
            await http.close()


def create_app() -> FastAPI:
    app = FastAPI(title="AutoAnime", version="2.0.0", lifespan=lifespan)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        body = exc.detail if isinstance(exc.detail, dict) and "code" in exc.detail else {"code": "not_found" if exc.status_code == 404 else "unknown", "detail": {}}
        _log_answer(request, exc.status_code, body, exc)
        return JSONResponse(body, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        body = {"code": "invalid_request", "detail": {"errors": [e.get("msg") for e in exc.errors()][:5]}}
        _log_answer(request, 422, body, exc)
        return JSONResponse(body, status_code=422)

    app.include_router(auth_api.router)
    for router in (system.router, schedule.router, library_api.router, downloads_api.router, settings.router, images_api.router,
                   collections_api.router, requests_api.router):
        app.include_router(router, dependencies=[Depends(auth_api.guard)])

    dist: Path = get_settings().frontend_dir
    if (dist / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"code": "not_found", "detail": {}}, status_code=404)
            target = dist / path
            if path and target.is_file() and dist in target.resolve().parents:
                return FileResponse(target)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
