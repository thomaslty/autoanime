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


class Storage(_Reference, Base):
    """The two NAS shares the app reads and writes: media (/media) and downloads (/downloads)."""
    __tablename__ = "storage"


class DataMigrationSource(_Reference, Base):
    __tablename__ = "data_migration_source"


class DataMigrationState(_Reference, Base):
    __tablename__ = "data_migration_state"


class CollectionState(_Reference, Base):
    __tablename__ = "collection_state"


class CollectionStep(_Reference, Base):
    __tablename__ = "collection_step"


class CollectionFileRole(_Reference, Base):
    __tablename__ = "collection_file_role"


class CollectionFileState(_Reference, Base):
    __tablename__ = "collection_file_state"


class SubtitleSource(_Reference, Base):
    __tablename__ = "subtitle_source"


class SubtitleLanguage(_Reference, Base):
    __tablename__ = "subtitle_language"


class SubtitleChoice(_Reference, Base):
    """What a season or an episode does with the Chinese tracks inside a file: keep it as downloaded, or burn one in."""
    __tablename__ = "subtitle_choice"


class DecisionMaker(_Reference, Base):
    __tablename__ = "decision_maker"


class MediaPlan(_Reference, Base):
    __tablename__ = "media_plan"


class ConvertStep(_Reference, Base):
    __tablename__ = "convert_step"


class MediaCheckType(_Reference, Base):
    __tablename__ = "media_check_type"


class MediaCheckSkipReason(_Reference, Base):
    __tablename__ = "media_check_skip_reason"


class AppUserRole(_Reference, Base):
    __tablename__ = "app_user_role"


class AnimeRequestState(_Reference, Base):
    __tablename__ = "anime_request_state"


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


class BangumiDataSeason(Base):
    """One Schedule season saved from bangumi-data; updated_time is its last successful sync."""
    __tablename__ = "bangumi_data_season"
    __table_args__ = (UniqueConstraint("year", "month"),)
    id: Mapped[int] = pk()
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class BangumiDataItem(Base):
    """One bangumi-data show; bangumi_subject_id is Bangumi's id, kept without a foreign key (bgm.tv may not have it yet)."""
    __tablename__ = "bangumi_data_item"
    id: Mapped[int] = pk()
    bangumi_subject_id: Mapped[int] = mapped_column(Integer, unique=True)
    name_ja: Mapped[str] = mapped_column(Text)
    name_zh: Mapped[str | None] = mapped_column(Text)
    begin_time: Mapped[datetime] = mapped_column(TZ)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class BangumiDataSeasonItem(Base):
    """Which bangumi-data shows are on which season, in bangumi-data's order."""
    __tablename__ = "bangumi_data_season_item"
    __table_args__ = (UniqueConstraint("bangumi_data_season_id", "bangumi_data_item_id"),)
    id: Mapped[int] = pk()
    bangumi_data_season_id: Mapped[int] = mapped_column(ForeignKey("bangumi_data_season.id", ondelete="CASCADE"))
    bangumi_data_item_id: Mapped[int] = mapped_column(ForeignKey("bangumi_data_item.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class AcgsecretsSeason(Base):
    """One Schedule season saved from acgsecrets.hk; updated_time is its last successful sync."""
    __tablename__ = "acgsecrets_season"
    __table_args__ = (UniqueConstraint("year", "month"),)
    id: Mapped[int] = pk()
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class AcgsecretsAnime(Base):
    """One acgsecrets show; the key is acgsecrets' own id (/anime/2279/). bangumi_subject_id and syoboi_title_id are the
    other sites' ids, kept without foreign keys."""
    __tablename__ = "acgsecrets_anime"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    bangumi_subject_id: Mapped[int | None] = mapped_column(Integer)
    syoboi_title_id: Mapped[int | None] = mapped_column(Integer)
    name_zh: Mapped[str] = mapped_column(Text)
    name_ja: Mapped[str] = mapped_column(Text)
    premiere_date: Mapped[date | None]
    cover_path: Mapped[str | None] = mapped_column(Text)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class AcgsecretsSeasonAnime(Base):
    """Which acgsecrets shows are on which season, in the page's order."""
    __tablename__ = "acgsecrets_season_anime"
    __table_args__ = (UniqueConstraint("acgsecrets_season_id", "acgsecrets_anime_id"),)
    id: Mapped[int] = pk()
    acgsecrets_season_id: Mapped[int] = mapped_column(ForeignKey("acgsecrets_season.id", ondelete="CASCADE"))
    acgsecrets_anime_id: Mapped[int] = mapped_column(ForeignKey("acgsecrets_anime.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class SyoboiQuarter(Base):
    """One quarter saved from cal.syoboi.jp (/quarter/2026q4 is year 2026, quarter 4)."""
    __tablename__ = "syoboi_quarter"
    __table_args__ = (UniqueConstraint("year", "quarter"),)
    id: Mapped[int] = pk()
    year: Mapped[int] = mapped_column(Integer)
    quarter: Mapped[int] = mapped_column(Integer)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class SyoboiTitle(Base):
    """One syoboi title; the key is its TID. Japanese name only; bangumi_subject_id is Bangumi's id, no foreign key."""
    __tablename__ = "syoboi_title"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    bangumi_subject_id: Mapped[int | None] = mapped_column(Integer)
    name_ja: Mapped[str] = mapped_column(Text)
    premiere_date: Mapped[date | None]
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class SyoboiQuarterTitle(Base):
    """Which syoboi titles are on which quarter, in the page's order."""
    __tablename__ = "syoboi_quarter_title"
    __table_args__ = (UniqueConstraint("syoboi_quarter_id", "syoboi_title_id"),)
    id: Mapped[int] = pk()
    syoboi_quarter_id: Mapped[int] = mapped_column(ForeignKey("syoboi_quarter.id", ondelete="CASCADE"))
    syoboi_title_id: Mapped[int] = mapped_column(ForeignKey("syoboi_title.id", ondelete="CASCADE"))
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
    # Episodes in all earlier TheTVDB seasons, for the finder's absolute numbering.
    previous_episode_count: Mapped[int] = mapped_column(Integer, server_default="0")
    # Every episode follows this unless it has its own pick; track:zh-Hant is what the check did before there was a choice.
    subtitle_choice_code: Mapped[str] = mapped_column(ForeignKey("subtitle_choice.code"), server_default="track:zh-Hant")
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


class AnimeTvdbSeason(Base):
    """One row per season TheTVDB lists for a show, tracked or not, so the anime page can show the ones nobody tracks."""
    __tablename__ = "anime_tvdb_season"
    __table_args__ = (UniqueConstraint("anime_id", "season_number"),)
    id: Mapped[int] = pk()
    anime_id: Mapped[int] = mapped_column(ForeignKey("anime.id", ondelete="CASCADE"))
    season_number: Mapped[int] = mapped_column(Integer)
    episode_count: Mapped[int] = mapped_column(Integer)
    first_air_date: Mapped[date | None]
    # The Schedule tile this season was added as. Bangumi's id, kept without a foreign key: the show may be saved only by
    # a backup site (acgsecrets, bangumi-data, syoboi).
    bangumi_subject_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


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
    # NULL: follows the season's subtitle_choice_code.
    subtitle_choice_code: Mapped[str | None] = mapped_column(ForeignKey("subtitle_choice.code"))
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


class StorageOutage(Base):
    """One time /media or /downloads stopped answering: written when found away, updated once when it answers again."""
    __tablename__ = "storage_outage"
    id: Mapped[int] = pk()
    storage_code: Mapped[str] = mapped_column(ForeignKey("storage.code"))
    error_message: Mapped[str] = mapped_column(Text)
    restored: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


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


# --- Phase 2: what each file holds and what the convert does; collections (Backfill) ---------------------------------

class Collection(Base):
    """One Backfill: a whole-season release read, planned and downloaded as a whole. Show and season: its release."""
    __tablename__ = "collection"
    id: Mapped[int] = pk()
    anime_season_release_id: Mapped[int] = mapped_column(ForeignKey("anime_season_release.id", ondelete="CASCADE"), unique=True)
    dmhy_page_url: Mapped[str | None] = mapped_column(Text)  # NULL for a magnet, a .torrent or a pack an RSS link found
    collection_state_code: Mapped[str] = mapped_column(ForeignKey("collection_state.code"))
    collection_step_code: Mapped[str | None] = mapped_column(ForeignKey("collection_step.code"))  # NULL once reading ends
    error_reason_code: Mapped[str | None] = mapped_column(ForeignKey("error_reason.code"))
    season_decision_maker_code: Mapped[str] = mapped_column(ForeignKey("decision_maker.code"))
    season_confidence: Mapped[Decimal] = mapped_column(Numeric(3, 2))
    season_note: Mapped[str | None] = mapped_column(Text)
    folders_decision_maker_code: Mapped[str | None] = mapped_column(ForeignKey("decision_maker.code"))  # NULL while reading
    folders_confidence: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    folders_note: Mapped[str | None] = mapped_column(Text)
    # Both NULL: "As suggested". Otherwise a kind of subtitle, like track + zh-Hant, for every episode.
    quick_subtitle_source_code: Mapped[str | None] = mapped_column(ForeignKey("subtitle_source.code"))
    quick_subtitle_language_code: Mapped[str | None] = mapped_column(ForeignKey("subtitle_language.code"))
    replace_existing: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    release: Mapped[AnimeSeasonRelease] = relationship()
    files: Mapped[list["CollectionFile"]] = relationship(
        back_populates="collection", order_by="CollectionFile.file_index", cascade="all, delete-orphan", passive_deletes=True,
        foreign_keys="CollectionFile.collection_id",
    )


class CollectionFile(Base):
    """One file in a collection's torrent: an episode, a subtitle or font archive, or an extra never downloaded."""
    __tablename__ = "collection_file"
    __table_args__ = (UniqueConstraint("collection_id", "file_index"),)
    id: Mapped[int] = pk()
    collection_id: Mapped[int] = mapped_column(ForeignKey("collection.id", ondelete="CASCADE"))
    file_index: Mapped[int] = mapped_column(Integer)  # libtorrent's file index
    path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    collection_file_role_code: Mapped[str] = mapped_column(ForeignKey("collection_file_role.code"))
    episode_number: Mapped[int | None] = mapped_column(Integer)  # NULL on files that are not episodes
    episode_decision_maker_code: Mapped[str | None] = mapped_column(ForeignKey("decision_maker.code"))
    episode_confidence: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    skipped_by_user: Mapped[bool] = mapped_column(Boolean, server_default="false")
    suggested_collection_file_subtitle_id: Mapped[int | None] = mapped_column(
        ForeignKey("collection_file_subtitle.id", ondelete="SET NULL", use_alter=True, name="fk_collection_file_suggested_subtitle"))
    suggestion_decision_maker_code: Mapped[str | None] = mapped_column(ForeignKey("decision_maker.code"))
    suggestion_confidence: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    suggestion_note: Mapped[str | None] = mapped_column(Text)
    # NULL: follow the quick setting or the suggestion.
    chosen_collection_file_subtitle_id: Mapped[int | None] = mapped_column(
        ForeignKey("collection_file_subtitle.id", ondelete="SET NULL", use_alter=True, name="fk_collection_file_chosen_subtitle"))
    video_codec: Mapped[str | None] = mapped_column(Text)  # ffprobe's codec name, read from the start and the middle of the file
    video_bit_depth: Mapped[int | None] = mapped_column(Integer)
    audio_codec: Mapped[str | None] = mapped_column(Text)
    collection_file_state_code: Mapped[str] = mapped_column(ForeignKey("collection_file_state.code"))
    anime_episode_id: Mapped[int | None] = mapped_column(ForeignKey("anime_episode.id", ondelete="SET NULL"), unique=True)
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    collection: Mapped[Collection] = relationship(back_populates="files", foreign_keys=[collection_id])
    subtitles: Mapped[list["CollectionFileSubtitle"]] = relationship(
        back_populates="file", order_by="CollectionFileSubtitle.id", cascade="all, delete-orphan", passive_deletes=True,
        foreign_keys="CollectionFileSubtitle.collection_file_id",
    )


class CollectionFileSubtitle(Base):
    """One subtitle a collection file can use: a track inside it, a file (loose or in an archive), or the picture itself."""
    __tablename__ = "collection_file_subtitle"
    id: Mapped[int] = pk()
    collection_file_id: Mapped[int] = mapped_column(ForeignKey("collection_file.id", ondelete="CASCADE"))
    subtitle_source_code: Mapped[str] = mapped_column(ForeignKey("subtitle_source.code"))
    subtitle_language_code: Mapped[str | None] = mapped_column(ForeignKey("subtitle_language.code"))
    track_number: Mapped[int | None] = mapped_column(Integer)  # only on track: the stream's number, like #3
    source_collection_file_id: Mapped[int | None] = mapped_column(ForeignKey("collection_file.id", ondelete="CASCADE"))
    path_in_archive: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str | None] = mapped_column(Text)
    sample_line: Mapped[str | None] = mapped_column(Text)
    sync_match: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))  # measured after a failed in-sync check
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    file: Mapped[CollectionFile] = relationship(back_populates="subtitles", foreign_keys=[collection_file_id])


class AnimeEpisodeMedia(Base):
    """What the check found in one episode's downloaded file, and what the convert does with it."""
    __tablename__ = "anime_episode_media"
    id: Mapped[int] = pk()
    anime_episode_id: Mapped[int] = mapped_column(ForeignKey("anime_episode.id", ondelete="CASCADE"), unique=True)
    source_path: Mapped[str] = mapped_column(Text)
    video_codec: Mapped[str] = mapped_column(Text)
    video_bit_depth: Mapped[int] = mapped_column(Integer)
    audio_codec: Mapped[str | None] = mapped_column(Text)
    # All NULL when no Chinese subtitles were found (plan hold).
    subtitle_source_code: Mapped[str | None] = mapped_column(ForeignKey("subtitle_source.code"))
    subtitle_language_code: Mapped[str | None] = mapped_column(ForeignKey("subtitle_language.code"))
    subtitle_track_number: Mapped[int | None] = mapped_column(Integer)
    subtitle_file_path: Mapped[str | None] = mapped_column(Text)
    subtitle_title: Mapped[str | None] = mapped_column(Text)
    subtitle_decision_maker_code: Mapped[str | None] = mapped_column(ForeignKey("decision_maker.code"))
    subtitle_confidence: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    subtitle_note: Mapped[str | None] = mapped_column(Text)
    media_plan_code: Mapped[str] = mapped_column(ForeignKey("media_plan.code"))
    convert_step_code: Mapped[str | None] = mapped_column(ForeignKey("convert_step.code"))
    convert_progress: Mapped[Decimal] = mapped_column(Numeric(5, 4), server_default="0")
    output_path: Mapped[str | None] = mapped_column(Text)
    error_reason_code: Mapped[str | None] = mapped_column(ForeignKey("error_reason.code"))
    error_message: Mapped[str | None] = mapped_column(Text)
    kept_as_is: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()

    checks: Mapped[list["AnimeEpisodeMediaCheck"]] = relationship(
        back_populates="media", order_by="AnimeEpisodeMediaCheck.id", cascade="all, delete-orphan", passive_deletes=True)
    subtitles: Mapped[list["AnimeEpisodeMediaSubtitle"]] = relationship(
        back_populates="media", order_by="AnimeEpisodeMediaSubtitle.subtitle_track_number", cascade="all, delete-orphan",
        passive_deletes=True)


class AnimeEpisodeMediaSubtitle(Base):
    """One text subtitle track the check read in the file, with its language by the lines. Only inserted; each check replaces them."""
    __tablename__ = "anime_episode_media_subtitle"
    id: Mapped[int] = pk()
    anime_episode_media_id: Mapped[int] = mapped_column(ForeignKey("anime_episode_media.id", ondelete="CASCADE"))
    subtitle_track_number: Mapped[int] = mapped_column(Integer)
    subtitle_language_code: Mapped[str] = mapped_column(ForeignKey("subtitle_language.code"))
    subtitle_title: Mapped[str | None] = mapped_column(Text)  # NULL on a track with no title
    created_time: Mapped[datetime] = created()

    media: Mapped[AnimeEpisodeMedia] = relationship(back_populates="subtitles")


class AnimeEpisodeMediaCheck(Base):
    """One check after converting: Traditional, in sync, or the picture. Only inserted; Redo deletes and runs again."""
    __tablename__ = "anime_episode_media_check"
    __table_args__ = (UniqueConstraint("anime_episode_media_id", "media_check_type_code"),)
    id: Mapped[int] = pk()
    anime_episode_media_id: Mapped[int] = mapped_column(ForeignKey("anime_episode_media.id", ondelete="CASCADE"))
    media_check_type_code: Mapped[str] = mapped_column(ForeignKey("media_check_type.code"))
    passed: Mapped[bool | None] = mapped_column(Boolean)  # NULL when skipped
    media_check_skip_reason_code: Mapped[str | None] = mapped_column(ForeignKey("media_check_skip_reason.code"))
    decision_maker_code: Mapped[str] = mapped_column(ForeignKey("decision_maker.code"))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    sync_offset_seconds: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    sync_match: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    note: Mapped[str | None] = mapped_column(Text)
    created_time: Mapped[datetime] = created()

    media: Mapped[AnimeEpisodeMedia] = relationship(back_populates="checks")


class AppUser(Base):
    """One person who signed in through Authentik; `subject` is Authentik's `sub`, the role is read again on each sign-in."""
    __tablename__ = "app_user"
    id: Mapped[int] = pk()
    subject: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    app_user_role_code: Mapped[str] = mapped_column(ForeignKey("app_user_role.code"))
    ui_language_code: Mapped[str | None] = mapped_column(ForeignKey("language.code"))  # NULL: the app's
    title_language_code: Mapped[str | None] = mapped_column(ForeignKey("language.code"))  # NULL: the app's
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class AppUserSession(Base):
    """One signed-in browser: only the sha256 of its cookie is kept."""
    __tablename__ = "app_user_session"
    id: Mapped[int] = pk()
    app_user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    expires_time: Mapped[datetime] = mapped_column(TZ)
    created_time: Mapped[datetime] = created()


class AnimeRequest(Base):
    """A user asked for a show; exactly one of anime_request_bangumi_subject / anime_request_tmdb_show says which."""
    __tablename__ = "anime_request"
    id: Mapped[int] = pk()
    app_user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    anime_request_state_code: Mapped[str] = mapped_column(ForeignKey("anime_request_state.code"))
    anime_id: Mapped[int | None] = mapped_column(ForeignKey("anime.id", ondelete="SET NULL"))  # the show once added
    created_time: Mapped[datetime] = created()
    updated_time: Mapped[datetime] = updated()


class AnimeRequestBangumiSubject(Base):
    """A request made on a Schedule tile."""
    __tablename__ = "anime_request_bangumi_subject"
    anime_request_id: Mapped[int] = mapped_column(ForeignKey("anime_request.id", ondelete="CASCADE"), primary_key=True)
    bangumi_subject_id: Mapped[int] = mapped_column(ForeignKey("bangumi_subject.id"))
    created_time: Mapped[datetime] = created()


class AnimeRequestTmdbShow(Base):
    """A request made in Search: the TMDB show as TMDB named it when asked (no TMDB table here)."""
    __tablename__ = "anime_request_tmdb_show"
    anime_request_id: Mapped[int] = mapped_column(ForeignKey("anime_request.id", ondelete="CASCADE"), primary_key=True)
    tmdb_id: Mapped[int] = mapped_column(Integer)
    name_zh: Mapped[str] = mapped_column(Text)
    name_original: Mapped[str] = mapped_column(Text)
    first_air_year: Mapped[int | None] = mapped_column(Integer)
    poster_path: Mapped[str | None] = mapped_column(Text)
    created_time: Mapped[datetime] = created()
