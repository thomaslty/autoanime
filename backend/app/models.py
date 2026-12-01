"""Tables, as approved in plan/autoanime-revamp/design.md ## Schema."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    ForeignKey,
    Identity,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

TZ = TIMESTAMP(timezone=True)


class Base(DeclarativeBase):
    pass


def pk() -> Mapped[int]:
    return mapped_column(BigInteger, Identity(always=True), primary_key=True)


def created() -> Mapped[datetime]:
    return mapped_column(TZ, server_default=func.now(), nullable=False)


def updated() -> Mapped[datetime]:
    return mapped_column(TZ, server_default=func.now(), onupdate=func.now(), nullable=False)


class _Reference:
    code: Mapped[str] = mapped_column(Text, primary_key=True)
    label_en: Mapped[str] = mapped_column(Text)
    label_zh_tw: Mapped[str] = mapped_column(Text)
    created_time: Mapped[datetime] = created()


class Language(_Reference, Base):
    __tablename__ = "language"


class AnimeStatus(_Reference, Base):
    __tablename__ = "anime_status"


class AnimeSeasonDownloadMode(_Reference, Base):
    __tablename__ = "anime_season_download_mode"


class AnimeEpisodeState(_Reference, Base):
    __tablename__ = "anime_episode_state"


class AnimeEpisodeEventType(_Reference, Base):
    __tablename__ = "anime_episode_event_type"


class ReleaseSource(_Reference, Base):
    __tablename__ = "release_source"


class TorrentState(_Reference, Base):
    __tablename__ = "torrent_state"


class SubgroupSource(_Reference, Base):
    __tablename__ = "subgroup_source"


class ErrorReason(_Reference, Base):
    __tablename__ = "error_reason"


class DataMigrationSource(_Reference, Base):
    __tablename__ = "data_migration_source"


class DataMigrationState(_Reference, Base):
    __tablename__ = "data_migration_state"


class Anime(Base):
    __tablename__ = "anime"
    id: Mapped[int] = pk()
    tmdb_id: Mapped[int] = mapped_column(Integer, unique=True)
    tvdb_id: Mapped[int | None] = mapped_column(Integer)
    name_zh: Mapped[str] = mapped_column(Text)
    name_original: Mapped[str] = mapped_column(Text)
    name_en: Mapped[str | None] = mapped_column(Text)
    first_air_year: Mapped[int] = mapped_column(Integer)
    overview: Mapped[str] = mapped_column(Text, server_default="")
    poster_url: Mapped[str | None] = mapped_column(Text)
    anime_status_code: Mapped[str] = mapped_column(ForeignKey("anime_status.code"))
    library_folder: Mapped[str] = mapped_column(Text, unique=True)
    # NULL until the hourly tick fetches the show again from TMDB and TheTVDB.
    last_fetched_time: Mapped[datetime | None] = mapped_column(TZ)
    # A Chinese name you typed is never overwritten by a later fetch.
    name_zh_set_by_user: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    seasons: Mapped[list["AnimeSeason"]] = relationship(
        back_populates="anime", order_by="AnimeSeason.season_number", cascade="all, delete-orphan", passive_deletes=True
    )


class AnimeAlias(Base):
    """Other names of a show from TheTVDB and TMDB, for the release finder's search."""
    __tablename__ = "anime_alias"
    __table_args__ = (UniqueConstraint("anime_id", "name"),)
    id: Mapped[int] = pk()
    anime_id: Mapped[int] = mapped_column(ForeignKey("anime.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    created_time: Mapped[datetime] = created()


class BangumiSeason(Base):
    """One Schedule season fetched from Bangumi; updated_time is the last successful fetch."""
    __tablename__ = "bangumi_season"
    __table_args__ = (UniqueConstraint("year", "month"),)
    id: Mapped[int] = pk()
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class BangumiSubject(Base):
    """One Bangumi show; the key is Bangumi's own subject id."""
    __tablename__ = "bangumi_subject"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name_zh: Mapped[str] = mapped_column(Text)
    name_ja: Mapped[str] = mapped_column(Text)
    air_weekday: Mapped[int | None] = mapped_column(Integer)
    premiere_date: Mapped[date | None]
    score: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    cover_path: Mapped[str | None] = mapped_column(Text)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class BangumiSeasonSubject(Base):
    """Which shows are on which season's Schedule page, in Bangumi's order."""
    __tablename__ = "bangumi_season_subject"
    __table_args__ = (UniqueConstraint("bangumi_season_id", "bangumi_subject_id"),)
    id: Mapped[int] = pk()
    bangumi_season_id: Mapped[int] = mapped_column(ForeignKey("bangumi_season.id", ondelete="CASCADE"))
    bangumi_subject_id: Mapped[int] = mapped_column(ForeignKey("bangumi_subject.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class AnimeSeason(Base):
    __tablename__ = "anime_season"
    __table_args__ = (UniqueConstraint("anime_id", "season_number"),)
    id: Mapped[int] = pk()
    anime_id: Mapped[int] = mapped_column(ForeignKey("anime.id", ondelete="CASCADE"))
    season_number: Mapped[int] = mapped_column(Integer)
    download_mode_code: Mapped[str] = mapped_column(ForeignKey("anime_season_download_mode.code"))
    episode_offset: Mapped[int] = mapped_column(Integer, server_default="0")
    bangumi_subject_id: Mapped[int | None] = mapped_column(
        ForeignKey("bangumi_subject.id", ondelete="SET NULL", name="fk_anime_season_bangumi_subject"))
    # Episodes in all earlier TheTVDB seasons, for the finder's absolute numbering.
    previous_episode_count: Mapped[int] = mapped_column(Integer, server_default="0")
    last_checked_time: Mapped[datetime | None] = mapped_column(TZ)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    anime: Mapped[Anime] = relationship(back_populates="seasons")
    episodes: Mapped[list["AnimeEpisode"]] = relationship(
        back_populates="season", order_by="AnimeEpisode.episode_number", cascade="all, delete-orphan", passive_deletes=True
    )
    links: Mapped[list["AnimeSeasonLink"]] = relationship(
        back_populates="season", order_by="AnimeSeasonLink.position", cascade="all, delete-orphan", passive_deletes=True
    )


class AnimeEpisode(Base):
    __tablename__ = "anime_episode"
    __table_args__ = (UniqueConstraint("anime_season_id", "episode_number"),)
    id: Mapped[int] = pk()
    anime_season_id: Mapped[int] = mapped_column(ForeignKey("anime_season.id", ondelete="CASCADE"))
    episode_number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(Text)
    air_date: Mapped[date | None]
    anime_episode_state_code: Mapped[str] = mapped_column(ForeignKey("anime_episode_state.code"))
    # The one chosen release; UNIQUE so one release never feeds two episodes.
    anime_season_release_id: Mapped[int | None] = mapped_column(
        ForeignKey("anime_season_release.id", ondelete="SET NULL", use_alter=True, name="fk_anime_episode_release"),
        unique=True,
    )
    file_path: Mapped[str | None] = mapped_column(Text)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    season: Mapped[AnimeSeason] = relationship(back_populates="episodes")
    release: Mapped["AnimeSeasonRelease | None"] = relationship(foreign_keys=[anime_season_release_id])


class AnimeEpisodeEvent(Base):
    __tablename__ = "anime_episode_event"
    id: Mapped[int] = pk()
    anime_episode_id: Mapped[int] = mapped_column(ForeignKey("anime_episode.id", ondelete="CASCADE"))
    anime_episode_event_type_code: Mapped[str] = mapped_column(ForeignKey("anime_episode_event_type.code"))
    description: Mapped[str] = mapped_column(Text)
    created_time: Mapped[datetime] = created()


class Subgroup(Base):
    __tablename__ = "subgroup"
    id: Mapped[int] = pk()
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str | None] = mapped_column(Text)
    name_pattern: Mapped[str | None] = mapped_column(Text)
    dmhy_team_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    subgroup_source_code: Mapped[str] = mapped_column(ForeignKey("subgroup_source.code"))
    language_label: Mapped[str | None] = mapped_column(Text)
    sample_title: Mapped[str | None] = mapped_column(Text)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class AnimeSeasonLink(Base):
    __tablename__ = "anime_season_link"
    id: Mapped[int] = pk()
    anime_season_id: Mapped[int] = mapped_column(ForeignKey("anime_season.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    url: Mapped[str] = mapped_column(Text)
    keyword: Mapped[str] = mapped_column(Text, server_default="")
    subgroup_id: Mapped[int | None] = mapped_column(ForeignKey("subgroup.id", ondelete="SET NULL"))
    episode_filter: Mapped[str] = mapped_column(Text)
    last_fetched_time: Mapped[datetime | None] = mapped_column(TZ)
    error_reason_code: Mapped[str | None] = mapped_column(ForeignKey("error_reason.code"))
    error_http_status_number: Mapped[int | None] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    season: Mapped[AnimeSeason] = relationship(back_populates="links")
    subgroup: Mapped[Subgroup | None] = relationship()


class AnimeSeasonRelease(Base):
    __tablename__ = "anime_season_release"
    __table_args__ = (UniqueConstraint("anime_season_id", "info_hash"),)
    id: Mapped[int] = pk()
    anime_season_id: Mapped[int] = mapped_column(ForeignKey("anime_season.id", ondelete="CASCADE"))
    anime_season_link_id: Mapped[int | None] = mapped_column(ForeignKey("anime_season_link.id", ondelete="SET NULL"))
    anime_episode_id: Mapped[int | None] = mapped_column(ForeignKey("anime_episode.id", ondelete="SET NULL"))
    release_source_code: Mapped[str] = mapped_column(ForeignKey("release_source.code"))
    subgroup_id: Mapped[int | None] = mapped_column(ForeignKey("subgroup.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text)
    info_hash: Mapped[str] = mapped_column(CHAR(40))
    magnet_uri: Mapped[str | None] = mapped_column(Text)
    torrent_file: Mapped[bytes | None] = mapped_column(LargeBinary)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    published_time: Mapped[datetime] = mapped_column(TZ)
    rss_episode_number: Mapped[int | None] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    subgroup: Mapped[Subgroup | None] = relationship()


class Torrent(Base):
    __tablename__ = "torrent"
    id: Mapped[int] = pk()
    anime_season_release_id: Mapped[int] = mapped_column(
        ForeignKey("anime_season_release.id", ondelete="CASCADE"), unique=True
    )
    torrent_state_code: Mapped[str] = mapped_column(ForeignKey("torrent_state.code"))
    save_path: Mapped[str] = mapped_column(Text)
    progress: Mapped[Decimal] = mapped_column(Numeric(5, 4), server_default="0")
    uploaded_bytes: Mapped[int] = mapped_column(BigInteger, server_default="0")
    fastresume: Mapped[bytes | None] = mapped_column(LargeBinary)
    seed_start_time: Mapped[datetime | None] = mapped_column(TZ)
    copy_deleted: Mapped[bool] = mapped_column(Boolean, server_default="false")
    error_reason_code: Mapped[str | None] = mapped_column(ForeignKey("error_reason.code"))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    release: Mapped[AnimeSeasonRelease] = relationship()


class AppSetting(Base):
    __tablename__ = "app_setting"
    id: Mapped[int] = pk()
    ui_language_code: Mapped[str] = mapped_column(ForeignKey("language.code"))
    title_language_code: Mapped[str] = mapped_column(ForeignKey("language.code"))
    late_night_as_next_day: Mapped[bool] = mapped_column(Boolean, default=False)
    max_active_downloads: Mapped[int] = mapped_column(Integer, default=3)
    download_limit_kbps: Mapped[int] = mapped_column(Integer, default=0)
    upload_limit_kbps: Mapped[int] = mapped_column(Integer, default=2048)
    listen_port: Mapped[int] = mapped_column(Integer, default=6881)
    seeding_ratio: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("1.00"))
    seeding_days: Mapped[int] = mapped_column(Integer, default=7)
    feed_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    preferred_resolution: Mapped[str] = mapped_column(Text, default="1080P")
    prefer_traditional: Mapped[bool] = mapped_column(Boolean, default=True)
    prefer_avc: Mapped[bool] = mapped_column(Boolean, default=True)
    llm_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    jellyfin_library_id: Mapped[str | None] = mapped_column(Text, nullable=True)  # Jellyfin's ItemId; NULL: no reload
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class DataMigrationStep(Base):
    __tablename__ = "data_migration_step"
    id: Mapped[int] = pk()
    data_migration_source_code: Mapped[str] = mapped_column(ForeignKey("data_migration_source.code"), unique=True)
    data_migration_state_code: Mapped[str] = mapped_column(ForeignKey("data_migration_state.code"))
    shows_done: Mapped[int] = mapped_column(Integer, server_default="0")
    shows_total: Mapped[int] = mapped_column(Integer, server_default="0")
    shows_added: Mapped[int] = mapped_column(Integer, server_default="0")
    shows_updated: Mapped[int] = mapped_column(Integer, server_default="0")
    links_imported: Mapped[int] = mapped_column(Integer, server_default="0")
    episodes_imported: Mapped[int] = mapped_column(Integer, server_default="0")
    error_reason_code: Mapped[str | None] = mapped_column(ForeignKey("error_reason.code"))
    next_retry_time: Mapped[datetime | None] = mapped_column(TZ)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()
