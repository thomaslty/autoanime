"""anime_season bangumi id without foreign key

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06 00:54:06.357163
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A season can link a show only a backup Schedule site (acgsecrets, bangumi-data, syoboi) has saved.
    op.drop_constraint(op.f('fk_anime_season_bangumi_subject'), 'anime_season', type_='foreignkey')


def downgrade() -> None:
    op.execute("UPDATE anime_season SET bangumi_subject_id = NULL WHERE bangumi_subject_id NOT IN (SELECT id FROM bangumi_subject)")
    op.create_foreign_key(op.f('fk_anime_season_bangumi_subject'), 'anime_season', 'bangumi_subject', ['bangumi_subject_id'], ['id'], ondelete='SET NULL')
