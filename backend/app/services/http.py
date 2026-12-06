"""One shared HTTP client per process; outside services see a generic client name only. Every call it makes is in the
log (LoggingTransport)."""
import logging
import re
import time

import httpx

USER_AGENT = "AutoAnime/2.0 (+https://github.com/thomaslty/autoanime)"
_client: httpx.AsyncClient | None = None
log = logging.getLogger(__name__)


def without_query(text: str) -> str:
    """An address's query string cut out: TMDB's api_key sits there."""
    return re.sub(r"\?[^\s'\"]*", "", text)


class LoggingTransport(httpx.AsyncHTTPTransport):
    """Each outside call as one line, by host and path only: an answer at DEBUG, an error answer or no answer at
    WARNING, with how long it took."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        where = f"{request.method} {request.url.host}{request.url.path}"
        started = time.monotonic()
        try:
            response = await super().handle_async_request(request)
        except Exception as e:
            log.warning("%s failed after %.1f s: %s: %s", where, time.monotonic() - started, type(e).__name__,
                        without_query(str(e))[:2000])
            raise
        took = time.monotonic() - started
        if response.status_code >= 400:
            body = (await response.aread()).decode(errors="replace")
            log.warning("%s → %d in %.2f s: %s", where, response.status_code, took, without_query(body)[:2000])
        else:
            size = response.headers.get("content-length")
            log.debug("%s → %d in %.2f s%s", where, response.status_code, took, f", {int(size) / 1024:.0f} KB" if size else "")
        return response


def client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True,
                                    headers={"User-Agent": USER_AGENT}, transport=LoggingTransport())
    return _client


async def close() -> None:
    if _client is not None:
        await _client.aclose()
