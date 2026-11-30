from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppSetting


async def load(session: AsyncSession) -> AppSetting:
    return await session.scalar(select(AppSetting).order_by(AppSetting.id).limit(1))
