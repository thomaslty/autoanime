"""Environment settings. Part 1 is read on every start; part 2 (MIGRATE_SONARR_*) only by the first-start migration."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "postgresql://autoanime:autoanime@postgres:5432/autoanime"
    tz: str = "America/Toronto"

    tmdb_api_key: str = ""
    tvdb_api_key: str = ""
    tvdb_pin: str = ""

    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""

    jellyfin_url: str = ""
    jellyfin_api_key: str = ""
    jellyfin_reload_gap_seconds: int = 30

    # Sign-in through Authentik (OIDC): on when OIDC_ISSUER is set; then the other three must be set too.
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    public_url: str = ""
    oidc_admin_group: str = "autoanime-admins"
    oidc_user_group: str = "autoanime-users"

    # Log files under <data_dir>/log, one per day. The released image sets INFO (Dockerfile); running from source logs DEBUG.
    log_level: str = "DEBUG"
    log_retention_days: int = 30

    # Phase 2 media: 繁化姬 converts Simplified subtitles; every burned-in subtitle uses the prepared font.
    zhconvert_url: str = "https://api.zhconvert.org"
    font_dir: Path = Path("/app/fonts")
    font_name: str = "GenSenRounded2 TW R"

    migrate_sonarr_url: str = ""
    migrate_sonarr_api_key: str = ""

    library_dir: Path = Path("/media")
    downloads_dir: Path = Path("/downloads")
    data_dir: Path = Path("/data")
    frontend_dir: Path = Path(__file__).resolve().parents[2] / "frontend" / "dist"

    # Off in tests that drive the pieces themselves.
    start_engine: bool = True
    start_worker: bool = True
    run_migration: bool = True

    @property
    def sqlalchemy_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)

    @property
    def jellyfin_configured(self) -> bool:
        return bool(self.jellyfin_url and self.jellyfin_api_key)

    @property
    def signin_enabled(self) -> bool:
        return bool(self.oidc_issuer)

    def signin_missing(self) -> list[str]:
        """With OIDC_ISSUER set, the names of the other sign-in values still empty."""
        if not self.signin_enabled:
            return []
        values = {"OIDC_CLIENT_ID": self.oidc_client_id, "OIDC_CLIENT_SECRET": self.oidc_client_secret, "PUBLIC_URL": self.public_url}
        return [name for name, value in values.items() if not value]


@lru_cache
def get_settings() -> Settings:
    return Settings()
