"""TheTVDB v4: season and episode numbers, air dates, English names — the numbering Sonarr and the library use."""
import asyncio
from dataclasses import dataclass, field
from datetime import date

import httpx

from app.config import get_settings
from app.services.http import client

BASE = "https://api4.thetvdb.com/v4"
STATUS = {"Continuing": "continuing", "Ended": "ended", "Upcoming": "upcoming"}
_token: str | None = None
_lock = asyncio.Lock()


class TvdbError(Exception):
    code = "tvdb_unreachable"


@dataclass
class TvdbEpisode:
    season: int
    number: int
    title: str | None
    air_date: date | None


@dataclass
class TvdbSeries:
    tvdb_id: int
    name: str
    name_en: str | None
    name_zhtw: str | None
    year: int | None
    status: str
    aliases: list[str] = field(default_factory=list)
    episodes: list[TvdbEpisode] = field(default_factory=list)

    def season(self, n: int) -> list[TvdbEpisode]:
        return [e for e in self.episodes if e.season == n]

    @property
    def season_numbers(self) -> list[int]:
        return sorted({e.season for e in self.episodes if e.season > 0})


async def _login() -> str:
    global _token
    async with _lock:
        if _token:
            return _token
        s = get_settings()
        body = {"apikey": s.tvdb_api_key} | ({"pin": s.tvdb_pin} if s.tvdb_pin else {})
        try:
            r = await client().post(f"{BASE}/login", json=body)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise TvdbError(str(e)) from e
        _token = r.json()["data"]["token"]
        return _token


async def _get(path: str, **params) -> dict:
    global _token
    for _ in range(2):
        token = await _login()
        try:
            r = await client().get(f"{BASE}{path}", params=params, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            raise TvdbError(str(e)) from e
        if r.status_code == 401:
            _token = None
            continue
        if r.status_code >= 400:
            raise TvdbError(f"HTTP {r.status_code} on {path}")
        return r.json()["data"]
    raise TvdbError("login refused")


def _date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


async def series(tvdb_id: int) -> TvdbSeries:
    d = await _get(f"/series/{tvdb_id}/extended", meta="translations", short="true")
    names = d.get("translations", {}).get("nameTranslations", [])
    first = lambda lang: next((t["name"] for t in names if t["language"] == lang and not t.get("isAlias")), None)
    s = TvdbSeries(
        tvdb_id=tvdb_id, name=d["name"], name_en=first("eng"), name_zhtw=first("zhtw"),
        year=int(d["year"]) if d.get("year") else None, status=STATUS.get((d.get("status") or {}).get("name"), "continuing"),
        aliases=[a["name"] for a in d.get("aliases", [])] + [t["name"] for t in names if t.get("isAlias")],
    )
    page = 0
    while True:
        data = await _get(f"/series/{tvdb_id}/episodes/default/eng", page=page)
        for e in data.get("episodes", []):
            if e.get("seasonNumber") is None or e.get("number") is None:
                continue
            s.episodes.append(TvdbEpisode(season=e["seasonNumber"], number=e["number"], title=e.get("name") or None, air_date=_date(e.get("aired"))))
        if len(data.get("episodes", [])) < 500:
            break
        page += 1
    s.episodes.sort(key=lambda e: (e.season, e.number))
    return s
