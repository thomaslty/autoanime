"""Feed items → releases → the one chosen release per episode.

Rules (brief, ## Decided):
- links are in order; the first link with a release for an episode wins;
- an episode that has a release keeps it, and one you skipped is never changed by a fetch;
- a removed episode waits again like a new one: auto downloads it, manual offers it;
- a new or reordered link only fills episodes nobody has a release for;
- an episode whose file is already in /media is In library and gets no release.
"""
import logging

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Anime, AnimeEpisode, AnimeSeason, AnimeSeasonLink, AnimeSeasonRelease, CollectionFile, Subgroup
from app.services import catalog, storage, subgroups, titles
from app.services.dmhy import FeedItem

log = logging.getLogger(__name__)

FILLABLE = ("not_aired", "wanted", "removed")


async def _episode_ids(session: AsyncSession, season_id: int) -> dict[int, int]:
    rows = await session.execute(select(AnimeEpisode.episode_number, AnimeEpisode.id).where(AnimeEpisode.anime_season_id == season_id))
    return {n: i for n, i in rows.all()}


def _match(link: AnimeSeasonLink, offset: int, title: str, episodes: dict[int, int]) -> tuple[int | None, int | None]:
    if titles.parse(title).is_pack:
        return None, None
    try:
        m = titles.match(link.episode_filter, title, offset)
    except titles.FilterError:
        return None, None
    if not m:
        return None, None
    rss, ep = m
    return rss, episodes.get(ep)


async def store_items(session: AsyncSession, link: AnimeSeasonLink, items: list[FeedItem]) -> int:
    """Upsert every item of one link's feed as a release of the season; returns how many the filter matched."""
    season = await session.get(AnimeSeason, link.anime_season_id)
    episodes = await _episode_ids(session, season.id)
    groups = await subgroups.ordered(session)
    link_group = await session.get(Subgroup, link.subgroup_id) if link.subgroup_id else None
    team = link_group.dmhy_team_id if link_group else None
    matched = 0
    for item in items:
        rss, episode_id = _match(link, season.episode_offset, item.title, episodes)
        matched += rss is not None
        group = subgroups.find(groups, item.title, team) or link_group
        stmt = insert(AnimeSeasonRelease).values(
            anime_season_id=season.id, anime_season_link_id=link.id, anime_episode_id=episode_id,
            release_source_code="rss", subgroup_id=group.id if group else None, title=item.title,
            info_hash=item.info_hash, magnet_uri=item.magnet, size_bytes=item.size_bytes, published_time=item.published,
            rss_episode_number=rss,
        ).on_conflict_do_update(
            index_elements=["anime_season_id", "info_hash"],
            set_={"anime_season_link_id": link.id, "anime_episode_id": episode_id, "rss_episode_number": rss},
            where=(AnimeSeasonRelease.release_source_code == "rss"),
        )
        await session.execute(stmt)
    await session.flush()
    return matched


async def rematch_season(session: AsyncSession, season: AnimeSeason) -> None:
    """Read every stored release again with each link's current filter and the season's offset."""
    episodes = await _episode_ids(session, season.id)
    links = {l.id: l for l in (await session.scalars(select(AnimeSeasonLink).where(AnimeSeasonLink.anime_season_id == season.id))).all()}
    releases = (await session.scalars(select(AnimeSeasonRelease).where(
        AnimeSeasonRelease.anime_season_id == season.id, AnimeSeasonRelease.anime_season_link_id.is_not(None)))).all()
    for r in releases:
        link = links.get(r.anime_season_link_id)
        if link:
            r.rss_episode_number, r.anime_episode_id = _match(link, season.episode_offset, r.title, episodes)
    await session.flush()


async def choose_releases(session: AsyncSession, season: AnimeSeason) -> list[int]:
    """Give each episode without a release or a file the first link's release. Returns the episodes now queued (auto mode).
    While /media is away nothing is chosen, since what you have can't be seen: the next feed check does it."""
    try:
        await catalog.look_for_files(session, await session.get(Anime, season.anime_id))
    except storage.StorageUnreachable as e:
        log.warning("season %s: no release chosen, what you have can't be seen: %s", season.id, e)
        return []
    auto = season.download_mode_code == "auto"
    queued, refilled = [], []
    # a removed episode that kept its release: auto downloads it again, manual offers it
    for ep in (await session.scalars(select(AnimeEpisode).where(
            AnimeEpisode.anime_season_id == season.id, AnimeEpisode.anime_season_release_id.is_not(None),
            AnimeEpisode.anime_episode_state_code == "removed"))).all():
        ep.anime_episode_state_code = "queued" if auto else "available"
        if auto:
            queued.append(ep.id)
    links = {l.id: l.position for l in (await session.scalars(select(AnimeSeasonLink).where(AnimeSeasonLink.anime_season_id == season.id))).all()}
    taken = set((await session.scalars(select(AnimeEpisode.anime_season_release_id).where(
        AnimeEpisode.anime_season_id == season.id, AnimeEpisode.anime_season_release_id.is_not(None)))).all())
    open_episodes = (await session.scalars(select(AnimeEpisode).where(
        AnimeEpisode.anime_season_id == season.id, AnimeEpisode.anime_season_release_id.is_(None),
        AnimeEpisode.anime_episode_state_code.in_(FILLABLE)))).all()
    for ep in open_episodes:
        candidates = (await session.scalars(select(AnimeSeasonRelease).where(
            AnimeSeasonRelease.anime_episode_id == ep.id, AnimeSeasonRelease.anime_season_link_id.is_not(None)))).all()
        candidates = [c for c in candidates if c.id not in taken and c.anime_season_link_id in links]
        if not candidates:
            continue
        candidates.sort(key=lambda c: (links[c.anime_season_link_id], titles.parse(c.title).repost, c.published_time))
        chosen = candidates[0]
        taken.add(chosen.id)
        ep.anime_season_release_id = chosen.id
        if ep.anime_episode_state_code == "removed":
            refilled.append(ep.id)
        if ep.anime_episode_state_code in ("wanted", "removed"):
            ep.anime_episode_state_code = "queued" if auto else "available"
            if auto:
                queued.append(ep.id)
    if refilled:  # an episode a collection brought leaves it, so the check reads the new download, not the pack's file
        await session.execute(update(CollectionFile).where(CollectionFile.anime_episode_id.in_(refilled)).values(anime_episode_id=None))
    await session.flush()
    return queued


async def set_mode(session: AsyncSession, season: AnimeSeason, mode: str) -> list[int]:
    """Manual takes queued episodes back to available; auto queues the available ones."""
    season.download_mode_code = mode
    src, dst = ("queued", "available") if mode == "manual" else ("available", "queued")
    ids = (await session.scalars(update(AnimeEpisode).where(
        AnimeEpisode.anime_season_id == season.id, AnimeEpisode.anime_episode_state_code == src)
        .values(anime_episode_state_code=dst).returning(AnimeEpisode.id))).all()
    return list(ids) if mode == "auto" else []
