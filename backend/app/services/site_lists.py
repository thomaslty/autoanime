"""Saving one Schedule site's season list into that site's own tables: the season row and its shows in order."""
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession


async def season_row(session: AsyncSession, model, **key):
    """The site's row for one season (year and month, or year and quarter), made when missing."""
    await session.execute(insert(model).values(**key).on_conflict_do_nothing())
    return await session.scalar(select(model).filter_by(**key))


async def save_list(session: AsyncSession, season, link_model, season_column: str, show_column: str, show_ids: list[int]) -> None:
    """The season now lists exactly these shows, in this order (first place wins on a repeat), and is marked synced now."""
    ids = list(dict.fromkeys(show_ids))
    if ids:
        stmt = insert(link_model).values([{season_column: season.id, show_column: s, "position": n} for n, s in enumerate(ids, 1)])
        await session.execute(stmt.on_conflict_do_update(index_elements=[season_column, show_column],
                                                         set_={"position": stmt.excluded.position, "updated_time": func.now()}))
    await session.execute(delete(link_model).where(getattr(link_model, season_column) == season.id,
                                                   getattr(link_model, show_column).not_in(ids)))
    season.updated_time = func.now()
