"""Real shows to seed tests with (ids and names from the server and TheTVDB)."""
from datetime import date, timedelta

from app.services import catalog
from app.services.tvdb import TvdbEpisode

TAIKONG = "一覺醒來就有了最強裝備跟太空船 決定以自家獨棟建築為目標當傭兵自由過活"
ANI_SUFFIX = "[1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]"


def weekly(first: date, count: int, season: int = 1) -> list[TvdbEpisode]:
    return [TvdbEpisode(season=season, number=n, title=f"Episode {n}", air_date=first + timedelta(days=7 * (n - 1)))
            for n in range(1, count + 1)]


async def taikong(session, mode="auto", folder=None):
    anime = await catalog.ensure_anime(
        session, tmdb_id=283692, tvdb_id=459942, name_zh=TAIKONG, name_original="目覚めたら最強装備と宇宙船持ちだったので、一戸建て目指して傭兵として自由に生きたい",
        name_en="Reborn as a Space Mercenary: I Woke Up Piloting the Strongest Starship!", year=2026, folder=folder)
    season = await catalog.ensure_season(session, anime, 1, weekly(date(2026, 10, 4), 12), mode=mode)
    return anime, season
