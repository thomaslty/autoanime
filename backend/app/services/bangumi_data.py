"""bangumi-data (github.com/bangumi-data/bangumi-data, CC BY 4.0), the Schedule's second site: one JSON file with every
show, saved per season into its own tables. A show is kept only with its Bangumi id (its `bangumi` site). Once a day every
show is saved with its TMDB id, which ties a Schedule tile, whichever site listed it, to a show you have."""
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BangumiDataItem, BangumiDataSeason, BangumiDataSeasonItem
from app.services.bangumi import BangumiError
from app.services.http import client
from app.services.names import to_taiwan
from app.services.site_lists import save_list, season_row

log = logging.getLogger(__name__)
DATA_URL = "https://cdn.jsdelivr.net/npm/bangumi-data@0.3/dist/data.json"
JAPAN = timezone(timedelta(hours=9))


class BangumiDataError(BangumiError):
    code = "bangumi_data_unreachable"


@dataclass
class Item:
    bangumi_subject_id: int
    name_ja: str
    name_zh: str | None
    begin_time: datetime
    tmdb_id: int | None


def japan_date(moment: datetime) -> date:
    return moment.astimezone(JAPAN).date()


def _bangumi_id(item: dict) -> int | None:
    sid = next((s.get("id") for s in item.get("sites") or [] if s.get("site") == "bangumi"), None)
    return int(sid) if sid and str(sid).isdigit() else None


def tmdb_id_of(item: dict) -> int | None:
    """`tv/134667/season/2` → 134667. TMDB's season number is not kept: it counts Re:Zero's fourth season as season 1,
    episode 67. A film, or a special (season 0), is not the show itself."""
    sid = next((s.get("id") for s in item.get("sites") or [] if s.get("site") == "tmdb"), None)
    m = re.match(r"tv/(\d+)(?!/season/0\b)(?:/|$)", str(sid or ""))
    return int(m.group(1)) if m else None


def shows(data: dict) -> list[Item]:
    """Every TV and web show with a Bangumi id, by start; a Bangumi id listed twice counts once."""
    out = {}
    for x in data["items"]:
        bid = _bangumi_id(x)
        if x.get("type") not in ("tv", "web") or not x.get("begin") or bid is None or bid in out:
            continue
        names = x.get("titleTranslate") or {}
        name_zh = (names.get("zh-Hant") or [None])[0] or to_taiwan((names.get("zh-Hans") or [""])[0]) or None
        out[bid] = Item(bid, x.get("title") or "", name_zh, datetime.fromisoformat(x["begin"].replace("Z", "+00:00")), tmdb_id_of(x))
    return sorted(out.values(), key=lambda i: i.begin_time)


def parse(data: dict, year: int, month: int) -> list[Item]:
    """The shows whose start, in Japan time, falls in the season's three months."""
    days = ((i, japan_date(i.begin_time)) for i in shows(data))
    return [i for i, day in days if day.year == year and month <= day.month < month + 3]


async def fetch() -> dict:
    try:
        r = await client().get(DATA_URL)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data.get("items"), list):
            raise ValueError("no items")
        return data
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        log.warning("bangumi-data did not answer: %r", e)
        raise BangumiDataError(str(e)) from e


async def _save(session: AsyncSession, items: list[Item]) -> dict[int, int]:
    """Insert or update the shows' rows; returns Bangumi id → row id."""
    stmt = insert(BangumiDataItem).values([
        {"bangumi_subject_id": i.bangumi_subject_id, "name_ja": i.name_ja, "name_zh": i.name_zh, "begin_time": i.begin_time,
         "tmdb_id": i.tmdb_id} for i in items])
    rows = await session.execute(stmt.on_conflict_do_update(
        index_elements=[BangumiDataItem.bangumi_subject_id],
        set_={"name_ja": stmt.excluded.name_ja, "name_zh": stmt.excluded.name_zh, "begin_time": stmt.excluded.begin_time,
              "tmdb_id": stmt.excluded.tmdb_id, "updated_time": func.now()},
    ).returning(BangumiDataItem.bangumi_subject_id, BangumiDataItem.id))
    return dict(rows.all())


async def save_all(session: AsyncSession) -> int:
    """Every show of every season, about 6,100, with its TMDB id. Writes no season list, so no tile comes or goes."""
    items = shows(await fetch())
    for i in range(0, len(items), 1000):
        await _save(session, items[i:i + 1000])
    await session.commit()
    log.info("bangumi-data: %d shows saved, %d with a TMDB id", len(items), sum(1 for i in items if i.tmdb_id))
    return len(items)


async def saved_all_time(session: AsyncSession) -> datetime | None:
    """When `save_all` last ran: a show on no season's list is written by nothing else."""
    return await session.scalar(select(func.max(BangumiDataItem.updated_time)).where(
        BangumiDataItem.id.not_in(select(BangumiDataSeasonItem.bangumi_data_item_id))))


async def sync(session: AsyncSession, key: str) -> int:
    """Download data.json and save the season's shows; a season it has no show for is an error, so the next site is tried."""
    year, month = (int(p) for p in key.split("-"))
    items = parse(await fetch(), year, month)
    if not items:
        log.warning("bangumi-data has no show for %s", key)
        raise BangumiDataError(f"no show for {key}")
    ids = await _save(session, items)
    season = await season_row(session, BangumiDataSeason, year=year, month=month)
    await save_list(session, season, BangumiDataSeasonItem, "bangumi_data_season_id", "bangumi_data_item_id",
                    [ids[i.bangumi_subject_id] for i in items])
    await session.commit()
    log.info("bangumi-data: %s saved, %d shows", key, len(items))
    return len(items)
