"""Requests: a user asks for a show from a Schedule tile (a Bangumi subject) or a Search result (a TMDB show); adding the
show turns every waiting request for it Added, the admin can decline one."""
import logging

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Anime,
    AnimeRequest,
    AnimeRequestBangumiSubject,
    AnimeRequestTmdbShow,
    AnimeTvdbSeason,
    AppUser,
    BangumiSubject,
)
from app.services import tmdb

log = logging.getLogger(__name__)


def query():
    """Each request with who asked and its show: (request, name of who asked, Bangumi subject or None, TMDB show or None)."""
    return (select(AnimeRequest, AppUser.name, BangumiSubject, AnimeRequestTmdbShow)
            .join(AppUser, AppUser.id == AnimeRequest.app_user_id)
            .outerjoin(AnimeRequestBangumiSubject, AnimeRequestBangumiSubject.anime_request_id == AnimeRequest.id)
            .outerjoin(BangumiSubject, BangumiSubject.id == AnimeRequestBangumiSubject.bangumi_subject_id)
            .outerjoin(AnimeRequestTmdbShow, AnimeRequestTmdbShow.anime_request_id == AnimeRequest.id))


async def listing(session: AsyncSession, user_id: int | None = None) -> list[tuple]:
    """Newest first; everyone's, or one person's."""
    q = query().order_by(AnimeRequest.created_time.desc(), AnimeRequest.id.desc())
    if user_id is not None:
        q = q.where(AnimeRequest.app_user_id == user_id)
    return list((await session.execute(q)).all())


async def one(session: AsyncSession, request_id: int) -> tuple | None:
    return (await session.execute(query().where(AnimeRequest.id == request_id))).first()


async def create(session: AsyncSession, user: AppUser, bangumi_id: int | None = None, tmdb_id: int | None = None) -> int | None:
    """The request's id; the person's waiting request for the same show when there is one. None: no such Bangumi show.
    A TMDB show's name and poster are read from TMDB (tmdb.TmdbError when it does not answer)."""
    same = (select(AnimeRequest.id).where(AnimeRequest.app_user_id == user.id, AnimeRequest.anime_request_state_code == "waiting"))
    if bangumi_id is not None:
        same = same.join(AnimeRequestBangumiSubject).where(AnimeRequestBangumiSubject.bangumi_subject_id == bangumi_id)
    else:
        same = same.join(AnimeRequestTmdbShow).where(AnimeRequestTmdbShow.tmdb_id == tmdb_id)
    if (found := await session.scalar(same.limit(1))) is not None:
        return found
    if bangumi_id is not None and await session.get(BangumiSubject, bangumi_id) is None:
        return None
    show = await tmdb.details(tmdb_id) if tmdb_id is not None else None
    request = AnimeRequest(app_user_id=user.id, anime_request_state_code="waiting")
    session.add(request)
    await session.flush()
    if show is not None:
        poster = show.poster_url.removeprefix(tmdb.POSTER) if show.poster_url else None
        session.add(AnimeRequestTmdbShow(anime_request_id=request.id, tmdb_id=show.tmdb_id, name_zh=show.name_zh,
                                         name_original=show.name_original, first_air_year=show.first_air_year, poster_path=poster))
    else:
        session.add(AnimeRequestBangumiSubject(anime_request_id=request.id, bangumi_subject_id=bangumi_id))
    await session.commit()
    log.info("%s requested %s", user.name, f"bangumi {bangumi_id}" if bangumi_id is not None else f"tmdb {tmdb_id}")
    return request.id


async def decline(session: AsyncSession, request_id: int) -> bool:
    """A waiting request turns Declined; False when there is no such request."""
    request = await session.get(AnimeRequest, request_id)
    if request is None:
        return False
    if request.anime_request_state_code == "waiting":
        request.anime_request_state_code = "declined"
        await session.commit()
        log.info("request %s declined", request_id)
    return True


async def mark_added(session: AsyncSession, anime: Anime) -> list[int]:
    """Every waiting request for this show turns Added: a Search one by its TMDB id, a Schedule one by a tile the show was
    added as. Returns their ids."""
    tiles = select(AnimeTvdbSeason.bangumi_subject_id).where(AnimeTvdbSeason.anime_id == anime.id,
                                                             AnimeTvdbSeason.bangumi_subject_id.is_not(None))
    ids = (await session.scalars(
        select(AnimeRequest.id)
        .outerjoin(AnimeRequestBangumiSubject, AnimeRequestBangumiSubject.anime_request_id == AnimeRequest.id)
        .outerjoin(AnimeRequestTmdbShow, AnimeRequestTmdbShow.anime_request_id == AnimeRequest.id)
        .where(AnimeRequest.anime_request_state_code == "waiting",
               or_(AnimeRequestBangumiSubject.bangumi_subject_id.in_(tiles), AnimeRequestTmdbShow.tmdb_id == anime.tmdb_id)))).all()
    if ids:
        await session.execute(update(AnimeRequest).where(AnimeRequest.id.in_(ids))
                              .values(anime_request_state_code="added", anime_id=anime.id))
        await session.commit()
        log.info("show %s added: requests %s turned Added", anime.id, ", ".join(map(str, ids)))
    return list(ids)


async def waiting_shows(session: AsyncSession, user_id: int) -> tuple[set[int], set[int]]:
    """The Bangumi subjects and TMDB shows this person has a waiting request for."""
    rows = (await session.execute(
        select(AnimeRequestBangumiSubject.bangumi_subject_id, AnimeRequestTmdbShow.tmdb_id)
        .select_from(AnimeRequest)
        .outerjoin(AnimeRequestBangumiSubject, AnimeRequestBangumiSubject.anime_request_id == AnimeRequest.id)
        .outerjoin(AnimeRequestTmdbShow, AnimeRequestTmdbShow.anime_request_id == AnimeRequest.id)
        .where(AnimeRequest.app_user_id == user_id, AnimeRequest.anime_request_state_code == "waiting"))).all()
    return {b for b, _ in rows if b is not None}, {t for _, t in rows if t is not None}


async def waiting_count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(AnimeRequest)
                                .where(AnimeRequest.anime_request_state_code == "waiting"))
