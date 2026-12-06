"""bangumi-data (github.com/bangumi-data/bangumi-data, CC BY 4.0), the Schedule's second site: one JSON file with every
show, saved per season into its own tables. A show is kept only with its Bangumi id (its `bangumi` site)."""
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlalchemy import func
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


def japan_date(moment: datetime) -> date:
    return moment.astimezone(JAPAN).date()


def _bangumi_id(item: dict) -> int | None:
    sid = next((s.get("id") for s in item.get("sites") or [] if s.get("site") == "bangumi"), None)
    return int(sid) if sid and str(sid).isdigit() else None


def parse(data: dict, year: int, month: int) -> list[Item]:
    """TV and web shows with a Bangumi id whose start, in Japan time, falls in the season's three months, by start."""
    out = []
    for x in data["items"]:
        bid = _bangumi_id(x)
        if x.get("type") not in ("tv", "web") or not x.get("begin") or bid is None:
            continue
        begin = datetime.fromisoformat(x["begin"].replace("Z", "+00:00"))
        day = japan_date(begin)
        if day.year != year or not month <= day.month < month + 3:
            continue
        names = x.get("titleTranslate") or {}
        name_zh = (names.get("zh-Hant") or [None])[0] or to_taiwan((names.get("zh-Hans") or [""])[0]) or None
        out.append(Item(bid, x.get("title") or "", name_zh, begin))
    return sorted(out, key=lambda i: i.begin_time)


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


async def sync(session: AsyncSession, key: str) -> int:
    """Download data.json and save the season's shows; a season it has no show for is an error, so the next site is tried."""
    year, month = (int(p) for p in key.split("-"))
    items = list({i.bangumi_subject_id: i for i in reversed(parse(await fetch(), year, month))}.values())[::-1]
    if not items:
        log.warning("bangumi-data has no show for %s", key)
        raise BangumiDataError(f"no show for {key}")
    stmt = insert(BangumiDataItem).values([
        {"bangumi_subject_id": i.bangumi_subject_id, "name_ja": i.name_ja, "name_zh": i.name_zh, "begin_time": i.begin_time}
        for i in items])
    rows = await session.execute(stmt.on_conflict_do_update(
        index_elements=[BangumiDataItem.bangumi_subject_id],
        set_={"name_ja": stmt.excluded.name_ja, "name_zh": stmt.excluded.name_zh, "begin_time": stmt.excluded.begin_time,
              "updated_time": func.now()},
    ).returning(BangumiDataItem.bangumi_subject_id, BangumiDataItem.id))
    ids = dict(rows.all())
    season = await season_row(session, BangumiDataSeason, year=year, month=month)
    await save_list(session, season, BangumiDataSeasonItem, "bangumi_data_season_id", "bangumi_data_item_id",
                    [ids[i.bangumi_subject_id] for i in items])
    await session.commit()
    log.info("bangumi-data: %s saved, %d shows", key, len(items))
    return len(items)
