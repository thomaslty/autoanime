"""Requests: a user's own (My requests) or everyone's (the admin's inbox), Request, and Decline."""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_user
from app.api.shapes import ApiError, hue_of, iso
from app.db import get_session
from app.events import hub
from app.services import images, requests, tmdb

router = APIRouter(prefix="/api")


def request_json(row) -> dict:
    r, asked_by, subject, show = row
    if subject is not None:
        source = {"source": "schedule", "bangumiId": subject.id, "tmdbId": None, "nameZh": subject.name_zh,
                  "nameJa": subject.name_ja, "nameOriginal": None, "firstAirYear": None, "weekday": subject.air_weekday,
                  "premiere": iso(subject.premiere_date), "posterUrl": images.cover_src(subject.cover_path), "hue": hue_of(subject.id)}
    else:
        source = {"source": "search", "bangumiId": None, "tmdbId": show.tmdb_id, "nameZh": show.name_zh, "nameJa": None,
                  "nameOriginal": show.name_original, "firstAirYear": show.first_air_year, "weekday": None, "premiere": None,
                  "posterUrl": images.poster_src(f"{tmdb.POSTER}{show.poster_path}") if show.poster_path else None,
                  "hue": hue_of(show.tmdb_id)}
    return {"id": r.id, "state": r.anime_request_state_code, **source, "animeId": r.anime_id, "requestedBy": {"name": asked_by},
            "createdAt": iso(r.created_time), "updatedAt": iso(r.updated_time)}


class RequestIn(BaseModel):
    bangumiId: int | None = None
    tmdbId: int | None = None

    @model_validator(mode="after")
    def one_show(self):
        if (self.bangumiId is None) == (self.tmdbId is None):
            raise ValueError("give bangumiId or tmdbId")
        return self


@router.get("/requests")
async def list_requests(request: Request, session: AsyncSession = Depends(get_session)):
    user = current_user(request)
    mine = user.id if user is not None and user.app_user_role_code != "admin" else None
    return [request_json(row) for row in await requests.listing(session, mine)]


@router.post("/requests")
async def create_request(body: RequestIn, request: Request, session: AsyncSession = Depends(get_session)):
    user = current_user(request)
    if user is None:
        raise ApiError("unauthorized", 401)
    try:
        request_id = await requests.create(session, user, bangumi_id=body.bangumiId, tmdb_id=body.tmdbId)
    except tmdb.TmdbError:
        raise ApiError("tmdb_unreachable", 502)
    if request_id is None:
        raise ApiError("not_found", 404)
    hub.publish("request.updated", {"id": request_id})
    return request_json(await requests.one(session, request_id))


@router.post("/requests/{request_id}/decline")
async def decline_request(request_id: int, session: AsyncSession = Depends(get_session)):
    if not await requests.decline(session, request_id):
        raise ApiError("not_found", 404)
    hub.publish("request.updated", {"id": request_id})
    return request_json(await requests.one(session, request_id))
