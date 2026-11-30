"""Bangumi: the airing schedule for the 新番表 wall. Names come in Simplified and are shown in Taiwan Traditional."""
from dataclasses import dataclass
from datetime import date

import httpx

from app.services.http import client
from app.services.names import to_taiwan

BASE = "https://api.bgm.tv"
QUARTER = {1: "winter", 4: "spring", 7: "summer", 10: "autumn"}


class BangumiError(Exception):
    code = "bangumi_unreachable"


@dataclass
class WallEntry:
    bangumi_id: int
    name_zh: str
    name_ja: str
    weekday: int | None
    premiere: str | None
    cover_path: str | None
    score: float | None


def season_key(day: date) -> str:
    return f"{day.year}-{((day.month - 1) // 3) * 3 + 1:02d}"


def season_index(today: date) -> list[dict]:
    """Next season, this season and the three before it."""
    y, m = today.year, ((today.month - 1) // 3) * 3 + 1
    out = []
    for step in (1, 0, -1, -2, -3):
        mm, yy = m + 3 * step, y
        while mm > 12:
            mm, yy = mm - 12, yy + 1
        while mm < 1:
            mm, yy = mm + 12, yy - 1
        out.append({"key": f"{yy}-{mm:02d}", "year": yy, "month": mm, "quarter": QUARTER[mm],
                    **({"current": True} if step == 0 else {}), **({"upcoming": True} if step == 1 else {})})
    return out


def _cover_path(images: dict) -> str | None:
    """The large cover's path after /pic/, like cover/l/52/fe/418229_gcFij.jpg. The image route asks Bangumi's resizer
    for it at 400 px: the 'common' cover is 150 px wide, blurry on the Schedule page's cards."""
    large = images.get("large") or ""
    host, _, path = large.partition("//lain.bgm.tv/pic/")
    return path if host in ("http:", "https:") and path.startswith("cover/l/") else None


def _entry(x: dict) -> WallEntry:
    images = x.get("images") or {}
    rating = x.get("rating") or {}
    premiere = x.get("air_date") or x.get("date") or None
    weekday = x.get("air_weekday")
    if not weekday and premiere:
        try:
            weekday = date.fromisoformat(premiere).isoweekday()
        except ValueError:
            weekday = None
    return WallEntry(bangumi_id=x["id"], name_zh=to_taiwan(x.get("name_cn") or x.get("name") or ""), name_ja=x.get("name") or "",
                     weekday=weekday, premiere=premiere or None, cover_path=_cover_path(images),
                     score=rating.get("score"))


async def _get(path: str, **params):
    try:
        r = await client().get(f"{BASE}{path}", params=params)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise BangumiError(str(e)) from e


async def calendar() -> list[WallEntry]:
    days = await _get("/calendar")
    return [_entry(x) for d in days for x in d.get("items", []) if x.get("type", 2) == 2]


async def browse(year: int, month: int) -> list[WallEntry]:
    out, offset = [], 0
    while True:
        data = await _get("/v0/subjects", type=2, cat=1, year=year, month=month, sort="rank", limit=50, offset=offset)
        out += [_entry(x) for x in data.get("data", [])]
        offset += 50
        if offset >= min(data.get("total", 0), 150):
            return out


async def season_entries(key: str, today: date) -> list[WallEntry]:
    if key == season_key(today):
        return await calendar()
    year, month = (int(p) for p in key.split("-"))
    return await browse(year, month)
