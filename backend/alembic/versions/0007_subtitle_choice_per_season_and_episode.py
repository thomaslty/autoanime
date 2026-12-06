"""subtitle choice per season and episode

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06 06:52:10.990577
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('subtitle_choice',
    sa.Column('code', sa.Text(), nullable=False),
    sa.Column('label_en', sa.Text(), nullable=False),
    sa.Column('label_zh_tw', sa.Text(), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('code')
    )
    op.create_table('anime_episode_media_subtitle',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('anime_episode_media_id', sa.BigInteger(), nullable=False),
    sa.Column('subtitle_track_number', sa.Integer(), nullable=False),
    sa.Column('subtitle_language_code', sa.Text(), nullable=False),
    sa.Column('subtitle_title', sa.Text(), nullable=True),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['anime_episode_media_id'], ['anime_episode_media.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['subtitle_language_code'], ['subtitle_language.code'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.add_column('anime_episode', sa.Column('subtitle_choice_code', sa.Text(), nullable=True))
    op.create_foreign_key('anime_episode_subtitle_choice_code_fkey', 'anime_episode', 'subtitle_choice', ['subtitle_choice_code'], ['code'])
    op.add_column('anime_season', sa.Column('subtitle_choice_code', sa.Text(), server_default='track:zh-Hant', nullable=False))
    # NOT VALID: the existing seasons hold 'track:zh-Hant' before seed.sql inserts that row, right after this upgrade
    # (bootstrap.upgrade_and_seed); every row written from here on is still checked.
    op.create_foreign_key('anime_season_subtitle_choice_code_fkey', 'anime_season', 'subtitle_choice', ['subtitle_choice_code'], ['code'],
                          postgresql_not_valid=True)


def downgrade() -> None:
    op.drop_constraint('anime_season_subtitle_choice_code_fkey', 'anime_season', type_='foreignkey')
    op.drop_column('anime_season', 'subtitle_choice_code')
    op.drop_constraint('anime_episode_subtitle_choice_code_fkey', 'anime_episode', type_='foreignkey')
    op.drop_column('anime_episode', 'subtitle_choice_code')
    op.drop_table('anime_episode_media_subtitle')
    op.drop_table('subtitle_choice')
