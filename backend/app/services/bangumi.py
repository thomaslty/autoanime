"""Bangumi: the airing schedule for the 新番表 wall. Names come in Simplified and are shown in Taiwan Traditional."""
import logging
from dataclasses import dataclass
from datetime import date

import httpx
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BangumiSeason, BangumiSeasonSubject, BangumiSubject
from app.services.http import client
from app.services.names import to_taiwan
from app.services.site_lists import save_list, season_row

log = logging.getLogger(__name__)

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


def _date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


async def sync(session: AsyncSession, key: str) -> int:
    """Download the season from bgm.tv and save it into bgm.tv's own tables: every show, its place on the page, shows gone
    from the list dropped from it, and the season marked synced. A season bgm.tv lists nothing for is an error, so the
    next site is tried."""
    year, month = (int(p) for p in key.split("-"))
    shows = list({e.bangumi_id: e for e in reversed(await season_entries(key, date.today()))}.values())[::-1]
    if not shows:
        log.warning("bgm.tv has no show for %s", key)
        raise BangumiError(f"no show for {key}")
    rows = [{"id": e.bangumi_id, "name_zh": e.name_zh, "name_ja": e.name_ja, "air_weekday": e.weekday,
             "premiere_date": _date(e.premiere), "score": e.score, "cover_path": e.cover_path} for e in shows]
    stmt = insert(BangumiSubject).values(rows)
    await session.execute(stmt.on_conflict_do_update(index_elements=[BangumiSubject.id], set_={
        **{c: stmt.excluded[c] for c in ("name_zh", "name_ja", "air_weekday", "premiere_date", "score", "cover_path")},
        "updated_time": func.now()}))
    season = await season_row(session, BangumiSeason, year=year, month=month)
    await save_list(session, season, BangumiSeasonSubject, "bangumi_season_id", "bangumi_subject_id", [e.bangumi_id for e in shows])
    await session.commit()
    log.info("bgm.tv: %s saved, %d shows", key, len(shows))
    return len(shows)
