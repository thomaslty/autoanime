"""TMDB v3: search and Traditional Chinese names, posters, overviews. Season numbers come from TheTVDB."""
from dataclasses import dataclass, field

import httpx

from app.config import get_settings
from app.services.http import client

BASE = "https://api.themoviedb.org/3"
POSTER = "https://image.tmdb.org/t/p/w342"


class TmdbError(Exception):
    code = "tmdb_unreachable"


@dataclass
class TmdbShow:
    tmdb_id: int
    name_zh: str
    name_original: str
    name_en: str | None
    first_air_year: int | None
    first_air_date: str | None
    overview: str
    poster_url: str | None
    animation: bool
    tvdb_id: int | None = None
    alt_titles: list[str] = field(default_factory=list)


async def _get(path: str, **params) -> dict:
    settings = get_settings()
    try:
        r = await client().get(f"{BASE}{path}", params={"api_key": settings.tmdb_api_key, **params})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise TmdbError(str(e)) from e
    return r.json()


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date and len(date) >= 4 else None


def _show(d: dict) -> TmdbShow:
    return TmdbShow(
        tmdb_id=d["id"], name_zh=d.get("name") or d.get("original_name") or "", name_original=d.get("original_name") or "",
        name_en=None, first_air_year=_year(d.get("first_air_date")), first_air_date=d.get("first_air_date") or None,
        overview=d.get("overview") or "", poster_url=f"{POSTER}{d['poster_path']}" if d.get("poster_path") else None,
        animation=16 in (d.get("genre_ids") or [g["id"] for g in d.get("genres", [])]),
    )


async def search(query: str) -> list[TmdbShow]:
    data = await _get("/search/tv", query=query, language="zh-TW", include_adult="false")
    shows = [_show(d) for d in data.get("results", [])]
    return sorted(shows, key=lambda s: not s.animation)


async def find_by_tvdb(tvdb_id: int) -> int | None:
    """The TMDB show with this TheTVDB id; None when TMDB has none for it."""
    found = (await _get(f"/find/{tvdb_id}", external_source="tvdb_id")).get("tv_results") or []
    return found[0]["id"] if len(found) == 1 else None


async def details(tmdb_id: int) -> TmdbShow:
    d = await _get(f"/tv/{tmdb_id}", language="zh-TW", append_to_response="external_ids,alternative_titles,translations")
    show = _show(d)
    translations = {f"{t['iso_639_1']}-{t['iso_3166_1']}": t["data"].get("name") for t in d.get("translations", {}).get("translations", [])}
    show.name_en = translations.get("en-US") or None
    # A zh-TW name equal to the original means TMDB has no Chinese name yet.
    zh = translations.get("zh-TW") or translations.get("zh-HK")
    show.name_zh = zh or show.name_zh
    show.tvdb_id = (d.get("external_ids") or {}).get("tvdb_id")
    show.alt_titles = [t["title"] for t in d.get("alternative_titles", {}).get("results", [])]
    return show
