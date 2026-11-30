"""The global subgroup priority list: which group a title belongs to, and learning a group from a download."""
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Subgroup
from app.services import titles
from app.services.names import normalize


async def ordered(session: AsyncSession) -> list[Subgroup]:
    return list((await session.scalars(select(Subgroup).order_by(Subgroup.position, Subgroup.id))).all())


def find(groups: list[Subgroup], title: str, team_id: int | None = None) -> Subgroup | None:
    if team_id:
        for g in groups:
            if g.dmhy_team_id == team_id:
                return g
    bare = titles.strip_repost(title)
    for g in groups:
        if g.name_pattern:
            try:
                if re.search(g.name_pattern, bare):
                    return g
            except re.error:
                continue
    raw = titles.group_of(title)
    if raw:
        key = normalize(raw)
        for g in groups:
            if g.name and normalize(g.name) == key:
                return g
    return None


def pattern_for(name: str) -> str:
    return r"^[【\[]" + re.escape(name) + r"[】\]]"


async def learn(session: AsyncSession, title: str, team_id: int | None = None) -> Subgroup | None:
    """A finished download from a group not on the list adds it at the bottom, as learned (certain)."""
    groups = await ordered(session)
    if find(groups, title, team_id):
        return None
    name = titles.group_of(title)
    if not name and not team_id:
        return None
    position = (await session.scalar(select(func.max(Subgroup.position)))) or 0
    g = Subgroup(position=position + 1, name=name, name_pattern=pattern_for(name) if name else None,
                 dmhy_team_id=team_id, subgroup_source_code="learned", language_label=titles.parse(title).subtitles,
                 sample_title=title)
    session.add(g)
    await session.flush()
    return g
