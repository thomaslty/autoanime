"""One shared HTTP client per process; outside services see a generic client name only."""
import httpx

USER_AGENT = "AutoAnime/2.0 (+https://github.com/thomaslty/autoanime)"
_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True,
                                    headers={"User-Agent": USER_AGENT})
    return _client


async def close() -> None:
    if _client is not None:
        await _client.aclose()
