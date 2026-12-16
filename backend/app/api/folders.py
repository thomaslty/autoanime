"""Unmatched folders: the list, code's and the AI's answer for one folder, and Match. Your own search is GET /api/tmdb/search."""
import asyncio
from collections import Counter

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.library import _candidate, _show, library_ids
from app.api.shapes import ApiError
from app.db import get_session
from app.events import hub
from app.models import AnimeSeason
from app.services import catalog, folders, storage, tmdb

router = APIRouter(prefix="/api/folders")


async def _folder(session: AsyncSession, name: str) -> folders.UnmatchedFolder:
    try:
        folder = await folders.one(session, name)
    except storage.StorageUnreachable:
        raise ApiError("library_unreachable", 503)
    if folder is None:
        raise ApiError("not_found", 404)
    return folder


async def _candidates(session: AsyncSession, shows: list[tmdb.TmdbShow]) -> list[dict]:
    ids = await library_ids(session)
    return list(await asyncio.gather(*(_candidate(s, ids, full=s) for s in shows)))


@router.get("")
async def list_folders(session: AsyncSession = Depends(get_session)):
    try:
        found = await folders.unmatched(session)
    except storage.StorageUnreachable:
        raise ApiError("library_unreachable", 503)
    out = []
    for f in found:
        read = [x for x in f.files if x.episodes]
        seasons = Counter(x.season for x in read if x.season is not None)
        out.append({"folder": f.path.name, "files": len(f.files), "seasons": [{"number": n, "files": c} for n, c in sorted(seasons.items())],
                    "noSeason": sum(1 for x in read if x.season is None), "unread": len(f.files) - len(read)})
    return out


@router.get("/code")
async def find_by_code(folder: str, session: AsyncSession = Depends(get_session)):
    """What code makes of the folder's name: its id, else its title on TMDB."""
    found = await _folder(session, folder)
    try:
        by, sure, shows = await folders.by_code(found.path.name)
        return {"by": by, "sure": sure, "candidates": await _candidates(session, shows)}
    except tmdb.TmdbError:
        raise ApiError("tmdb_unreachable", 502)


class FolderIn(BaseModel):
    folder: str


@router.post("/ai")
async def find_by_ai(body: FolderIn, session: AsyncSession = Depends(get_session)):
    """The AI names the show, TMDB turns the name into one. It can take up to a minute."""
    found = await _folder(session, body.folder)
    try:
        state, guess, shows = await folders.by_ai(session, found)
        return {"state": state, "name": (guess.name_ja or guess.name_en) if guess else None, "confidence": guess.confidence if guess else None,
                "reason": guess.reason if guess else None, "candidates": await _candidates(session, shows)}
    except tmdb.TmdbError:
        raise ApiError("tmdb_unreachable", 502)


class MatchIn(FolderIn):
    tmdbId: int
    seasonNumber: int | None = None


@router.post("/match")
async def match_folder(body: MatchIn, session: AsyncSession = Depends(get_session)):
    """The folder is this show: its files turn In library, seasons nobody tracks in manual mode. Nothing downloads, and no
    file is moved or renamed."""
    found = await _folder(session, body.folder)
    anime, show, series = await _show(session, body.tmdbId, folder=found.path.name)
    await catalog.refresh_anime(session, anime, show, series)
    try:
        done = await folders.match(session, found, anime, series, body.seasonNumber)
        if done["unread"] == len(found.files):  # nothing is saved, and the folder stays on the list
            raise ApiError("folder_not_matched", 409)
        await session.commit()
        await folders.unmatched(session)  # the sidebar's count
    except OSError as e:
        raise ApiError("library_unreachable", 503) from e
    except storage.StorageUnreachable:
        raise ApiError("library_unreachable", 503)
    for season_id in (await session.scalars(select(AnimeSeason.id).where(AnimeSeason.anime_id == anime.id))).all():
        hub.publish("season.updated", {"seasonId": season_id})
    return {"animeId": anime.id, **done}
