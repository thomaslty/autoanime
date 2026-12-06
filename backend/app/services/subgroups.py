"""The global subgroup priority list: which group a title belongs to, learning a group from a download, and recognizing the
group of a link saved with none."""
import re
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AnimeSeasonLink, AnimeSeasonRelease, Subgroup
from app.services import llm, titles
from app.services.names import normalize

READ_TITLES = 20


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


def rule_for(name: str, read: list[str]) -> str:
    """The bracket rule when a title starts with the name in brackets, else the name anywhere in the title."""
    bracket = pattern_for(name)
    return bracket if any(re.search(bracket, titles.strip_repost(t)) for t in read) else re.escape(name)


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


async def link_titles(session: AsyncSession, link: AnimeSeasonLink) -> tuple[list[str], bool]:
    """The link's newest titles its filter matched, or all of its titles when none matched (the bool says so)."""
    query = (select(AnimeSeasonRelease.title).where(AnimeSeasonRelease.anime_season_link_id == link.id)
             .order_by(AnimeSeasonRelease.published_time.desc(), AnimeSeasonRelease.id.desc()).limit(READ_TITLES))
    matched = list((await session.scalars(query.where(AnimeSeasonRelease.rss_episode_number.is_not(None)))).all())
    if matched:
        return matched, False
    return list((await session.scalars(query)).all()), True


async def recognize(session: AsyncSession, link: AnimeSeasonLink) -> dict:
    """The group of a link: code reads the group in brackets of its titles, the AI gets them only when code finds no name,
    and with the AI off or silent the name waits for you. onList is the row of your list the group already is."""
    read, from_all = await link_titles(session, link)
    groups = await ordered(session)
    found = {"linkId": link.id, "titles": len(read), "fromAll": from_all and bool(read), "listSize": len(groups), "ai": "not_asked"}
    sample = read[0] if read else ""
    guess = {"name": "", "pattern": "", "language": titles.parse(sample).subtitles or "" if sample else "", "sample": sample,
             "decidedBy": "you", "confidence": 0.0, "reason": ""}
    named = Counter(normalize(name) for name in map(titles.group_of, read) if name)
    if named:
        key, count = named.most_common(1)[0]
        sample = next(t for t in read if (titles.group_of(t) and normalize(titles.group_of(t)) == key))
        name = titles.group_of(sample)
        pattern = rule_for(name, [sample])
        guess = {"name": name, "pattern": pattern, "language": titles.parse(sample).subtitles or "", "sample": sample,
                 "decidedBy": "code", "confidence": round(count / len(read), 2), "reason": ""}
    elif read:
        if not await llm.ai_on(session):
            found["ai"] = "off"
        elif answer := await llm.subgroup_name(read):
            found["ai"] = "answered"
            sample = next(t for t in read if answer.name.lower() in t.lower())
            guess = {"name": answer.name, "pattern": re.escape(answer.name), "language": titles.parse(sample).subtitles or "",
                     "sample": sample, "decidedBy": "llm", "confidence": answer.confidence, "reason": answer.reason}
        else:
            found["ai"] = "silent"
    row = find(groups, sample) if guess["name"] else None
    if row is None and guess["name"]:
        row = next((g for g in groups if g.name and normalize(g.name) == normalize(guess["name"])), None)
    found["onList"] = {"id": row.id, "position": groups.index(row) + 1, "name": row.name,
                       "source": row.subgroup_source_code} if row else None
    found["guess"] = guess
    return found


async def add(session: AsyncSession, *, name: str | None, pattern: str | None, team_id: int | None,
              language: str | None, sample: str | None = None) -> Subgroup:
    """A group you added (Settings, or a link's pop-up), at the bottom of the list."""
    position = (await session.scalar(select(func.max(Subgroup.position)))) or 0
    g = Subgroup(position=position + 1, name=name or None, name_pattern=pattern or (pattern_for(name) if name else None),
                 dmhy_team_id=team_id, subgroup_source_code="manual", language_label=language or None, sample_title=sample)
    session.add(g)
    await session.flush()
    return g


async def attach(session: AsyncSession, link: AnimeSeasonLink, group: Subgroup) -> None:
    """Tie the link to the group, and give the group to the link's releases that have none and that its rule matches."""
    link.subgroup_id = group.id
    releases = (await session.scalars(select(AnimeSeasonRelease).where(
        AnimeSeasonRelease.anime_season_link_id == link.id, AnimeSeasonRelease.subgroup_id.is_(None)))).all()
    for r in releases:
        if find([group], r.title):
            r.subgroup_id = group.id
    await session.flush()
