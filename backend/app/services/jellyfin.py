"""Jellyfin 10.11: the library list, a test call, and reloading one library.

The key travels in the Authorization header, never in the address, so it never reaches httpx's error text or a log.
An error keeps only its code and the status Jellyfin answered.
"""
import httpx

from app.config import get_settings
from app.services.http import client


class JellyfinError(Exception):
    code = "jellyfin_unreachable"

    def __init__(self, status: int | None = None):
        super().__init__(self.code)
        self.status = status


class JellyfinUnreachable(JellyfinError):
    """No answer, or an answer that is not Jellyfin's (5xx, a page that is not JSON)."""
    code = "jellyfin_unreachable"


class JellyfinKeyRejected(JellyfinError):
    code = "jellyfin_key_rejected"


class JellyfinLibraryMissing(JellyfinError):
    code = "jellyfin_library_missing"


async def _call(method: str, path: str) -> httpx.Response:
    s = get_settings()
    try:
        r = await client().request(method, s.jellyfin_url.rstrip("/") + path,
                                   headers={"Authorization": f'MediaBrowser Token="{s.jellyfin_api_key}"'})
    except httpx.HTTPError as e:
        raise JellyfinUnreachable() from e
    if r.status_code in (401, 403):
        raise JellyfinKeyRejected(r.status_code)
    if r.status_code == 404 and path.startswith("/Items/"):
        raise JellyfinLibraryMissing(404)
    if r.status_code >= 400:
        raise JellyfinUnreachable(r.status_code)
    return r


def _json(r: httpx.Response):
    try:
        return r.json()
    except ValueError as e:
        raise JellyfinUnreachable(r.status_code) from e


async def server_info() -> dict:
    info = _json(await _call("GET", "/System/Info"))
    return {"serverName": info.get("ServerName"), "version": info.get("Version")}


async def libraries() -> list[dict]:
    return [{"id": f.get("ItemId"), "name": f.get("Name"), "collectionType": f.get("CollectionType"),
             "refreshStatus": f.get("RefreshStatus")} for f in _json(await _call("GET", "/Library/VirtualFolders"))]


async def items(parent_id: str, item_type: str) -> list[dict]:
    """Every "Episode", "Season" or "Series" below a library or a show, with its path and its Etag, which is new with every save."""
    r = await _call("GET", f"/Items?ParentId={parent_id}&IncludeItemTypes={item_type}&Recursive=true&Fields=Path,Etag"
                           "&EnableImages=false&EnableUserData=false")
    return _json(r).get("Items", [])


async def is_identified(series_id: str) -> bool:
    """False for a show Jellyfin found on no metadata site: it has no name but its folder's."""
    found = _json(await _call("GET", f"/Items?Ids={series_id}&Fields=ProviderIds")).get("Items", [])
    return bool(found and found[0].get("ProviderIds"))


async def replace_metadata(item_id: str) -> None:
    """Jellyfin's Refresh metadata → Replace all metadata, for one episode, or a show with every episode in it."""
    await _call("POST", f"/Items/{item_id}/Refresh?metadataRefreshMode=FullRefresh&imageRefreshMode=FullRefresh&replaceAllMetadata=true")


async def fill_metadata(item_id: str) -> None:
    """Jellyfin's Refresh metadata → Search for missing metadata: an empty number comes from the file's name, nothing goes."""
    await _call("POST", f"/Items/{item_id}/Refresh?metadataRefreshMode=FullRefresh&imageRefreshMode=Default")


async def refresh_library(library_id: str) -> None:
    """Jellyfin queues a second call behind a running scan of the same library; it never cancels it. The two modes are
    those of its own scan: without them it adds a new file and reads nothing about it, so the episode has no season."""
    await _call("POST", f"/Items/{library_id}/Refresh?metadataRefreshMode=Default&imageRefreshMode=Default")
