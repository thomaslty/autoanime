"""Bring the database to the current schema and insert the seed rows. Runs on every start, before anything else."""
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config

from app.config import get_settings

BACKEND = Path(__file__).resolve().parents[1]


def upgrade_and_seed(database_url: str | None = None) -> None:
    url = database_url or get_settings().database_url
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["url"] = url.replace("postgresql://", "postgresql+psycopg://", 1)
    command.upgrade(cfg, "head")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute((BACKEND / "app" / "seed.sql").read_text())
