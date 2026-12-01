"""繁化姬 (zhconvert.org): Simplified → Traditional (Taiwan) for subtitle files. Its terms ask a program that uses the
API to credit it with a link, which Settings → Media and the collection page show."""
import logging
import time

import httpx

from app.config import get_settings
from app.services.http import client

log = logging.getLogger(__name__)


class ZhconvertError(Exception):
    code = "zhconvert_unreachable"

    def __init__(self, status: int | None = None, message: str = ""):
        self.message = message or f"zhconvert answered {status}"
        super().__init__(self.message)
        self.status = status


async def _call(text: str, converter: str) -> dict:
    url = f"{get_settings().zhconvert_url.rstrip('/')}/convert"
    try:
        r = await client().post(url, json={"text": text, "converter": converter}, timeout=120)
    except httpx.HTTPError as e:
        raise ZhconvertError(None, type(e).__name__) from e
    if r.status_code != 200:
        raise ZhconvertError(r.status_code)
    try:
        body = r.json()
    except ValueError as e:
        raise ZhconvertError(r.status_code, "not JSON") from e
    if body.get("code") != 0 or "text" not in (body.get("data") or {}):
        raise ZhconvertError(r.status_code, f"code {body.get('code')}: {body.get('msg')}")
    return body


async def convert(text: str, converter: str = "Taiwan") -> str:
    started = time.monotonic()
    body = await _call(text, converter)
    log.info("converted %d characters with %s in %.1f s", len(text), converter, time.monotonic() - started)
    return body["data"]["text"]


async def ping() -> dict:
    """For Settings → Media → Test: one short line, the time it took and the dictionary build."""
    started = time.monotonic()
    try:
        body = await _call("这是测试", "Taiwan")
    except ZhconvertError as e:
        log.warning("繁化姬 test failed: %s", e)
        return {"ok": False, "code": ZhconvertError.code}
    return {"ok": True, "latencyMs": int((time.monotonic() - started) * 1000), "dict": (body.get("revisions") or {}).get("build")}
