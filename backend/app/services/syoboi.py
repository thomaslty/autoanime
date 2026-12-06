"""cal.syoboi.jp (しょぼいカレンダー), the Schedule's fourth site: Japanese names only. One quarter page per sync
(/quarter/2026q4, which robots.txt allows; its Crawl-delay is 60 s). A title takes its Bangumi id from a saved acgsecrets
show linking its TID, else from a saved show with the same Japanese name; the Chinese name then comes from the other sites."""
import html
import logging
import re
from dataclasses import dataclass
from datetime import date

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AcgsecretsAnime, SyoboiQuarter, SyoboiQuarterTitle, SyoboiTitle
from app.services.bangumi import BangumiError
from app.services.http import client
from app.services.names import normalize
from app.services.site_lists import save_list, season_row

log = logging.getLogger(__name__)
BASE = "https://cal.syoboi.jp"
ITEM = re.compile(r'<li id="TID(\d+)">')


class SyoboiError(BangumiError):
    code = "syoboi_unreachable"


@dataclass
class Title:
    id: int
    name_ja: str
    premiere_date: date | None


def quarter_of(key: str) -> tuple[int, int]:
    year, month = (int(p) for p in key.split("-"))
    return year, (month - 1) // 3 + 1


def parse(page: str) -> list[Title]:
    marks = list(ITEM.finditer(page))
    out = []
    for n, m in enumerate(marks):
        block = page[m.start():marks[n + 1].start() if n + 1 < len(marks) else len(page)]
        title = re.search(r'href="/tid/' + m[1] + r'"[^>]*class="title"[^>]*>(.*?)</a>', block, re.S)
        if not title:
            continue
        first = re.search(r'class="StTime">\s*(\d{4})-(\d{2})-(\d{2})', block)
        out.append(Title(int(m[1]), html.unescape(re.sub(r"<[^>]+>", "", title[1])).strip(),
                         date(int(first[1]), int(first[2]), int(first[3])) if first else None))
    return out


async def fetch(year: int, quarter: int) -> list[Title]:
    try:
        r = await client().get(f"{BASE}/quarter/{year}q{quarter}")
        r.raise_for_status()
        titles = parse(r.text)
    except httpx.HTTPError as e:
        log.warning("syoboi did not answer for %dq%d: %r", year, quarter, e)
        raise SyoboiError(str(e)) from e
    if not titles:
        log.warning("syoboi: no title on %dq%d", year, quarter)
        raise SyoboiError(f"no title on {year}q{quarter}")
    return titles


async def sync(session: AsyncSession, key: str, known: dict[str, int]) -> int:
    year, quarter = quarter_of(key)
    titles = list({t.id: t for t in reversed(await fetch(year, quarter))}.values())[::-1]
    linked = dict((await session.execute(select(AcgsecretsAnime.syoboi_title_id, AcgsecretsAnime.bangumi_subject_id).where(
        AcgsecretsAnime.syoboi_title_id.in_([t.id for t in titles]), AcgsecretsAnime.bangumi_subject_id.is_not(None)))).all())
    rows = [{"id": t.id, "name_ja": t.name_ja, "premiere_date": t.premiere_date,
             "bangumi_subject_id": linked.get(t.id) or known.get(normalize(t.name_ja))} for t in titles]
    stmt = insert(SyoboiTitle).values(rows)
    await session.execute(stmt.on_conflict_do_update(index_elements=[SyoboiTitle.id], set_={
        **{c: stmt.excluded[c] for c in ("bangumi_subject_id", "name_ja", "premiere_date")}, "updated_time": func.now()}))
    season = await season_row(session, SyoboiQuarter, year=year, quarter=quarter)
    await save_list(session, season, SyoboiQuarterTitle, "syoboi_quarter_id", "syoboi_title_id", [t.id for t in titles])
    await session.commit()
    log.info("syoboi: %dq%d saved, %d titles, %d with a Bangumi id", year, quarter, len(titles),
             sum(1 for r in rows if r["bangumi_subject_id"]))
    return len(titles)


async def title_count(key: str) -> int:
    """How many titles this quarter's page lists: the Settings test."""
    return len(await fetch(*quarter_of(key)))
