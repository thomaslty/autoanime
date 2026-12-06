"""anime tvdb season

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06 06:35:27.373423
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('anime_tvdb_season',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('anime_id', sa.BigInteger(), nullable=False),
    sa.Column('season_number', sa.Integer(), nullable=False),
    sa.Column('episode_count', sa.Integer(), nullable=False),
    sa.Column('first_air_date', sa.Date(), nullable=True),
    sa.Column('bangumi_subject_id', sa.Integer(), nullable=True),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['anime_id'], ['anime.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('anime_id', 'season_number'),
    sa.UniqueConstraint('bangumi_subject_id')
    )
    # Each Schedule tile link moves with its season; the season's episodes give the count and first air date until the
    # next TheTVDB refresh writes the whole list. A Bangumi id on two seasons keeps the first.
    op.execute("""
        INSERT INTO anime_tvdb_season (anime_id, season_number, episode_count, first_air_date, bangumi_subject_id)
        SELECT s.anime_id, s.season_number, count(e.id), min(e.air_date), s.bangumi_subject_id
        FROM anime_season s LEFT JOIN anime_episode e ON e.anime_season_id = s.id
        WHERE s.id IN (SELECT min(id) FROM anime_season WHERE bangumi_subject_id IS NOT NULL GROUP BY bangumi_subject_id)
        GROUP BY s.id
    """)
    op.drop_column('anime_season', 'bangumi_subject_id')


def downgrade() -> None:
    op.add_column('anime_season', sa.Column('bangumi_subject_id', sa.INTEGER(), autoincrement=False, nullable=True))
    op.execute("""
        UPDATE anime_season s SET bangumi_subject_id = t.bangumi_subject_id
        FROM anime_tvdb_season t WHERE t.anime_id = s.anime_id AND t.season_number = s.season_number
    """)
    op.drop_table('anime_tvdb_season')
