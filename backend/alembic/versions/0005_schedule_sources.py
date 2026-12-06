"""schedule sources

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06 00:38:34.656872
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The nine tables of the three backup Schedule sites; bgm.tv keeps bangumi_season, bangumi_subject, bangumi_season_subject.
    op.create_table('acgsecrets_anime',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('bangumi_subject_id', sa.Integer(), nullable=True),
    sa.Column('syoboi_title_id', sa.Integer(), nullable=True),
    sa.Column('name_zh', sa.Text(), nullable=False),
    sa.Column('name_ja', sa.Text(), nullable=False),
    sa.Column('premiere_date', sa.Date(), nullable=True),
    sa.Column('cover_path', sa.Text(), nullable=True),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('acgsecrets_season',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('year', sa.Integer(), nullable=False),
    sa.Column('month', sa.Integer(), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('year', 'month')
    )
    op.create_table('bangumi_data_item',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('bangumi_subject_id', sa.Integer(), nullable=False),
    sa.Column('name_ja', sa.Text(), nullable=False),
    sa.Column('name_zh', sa.Text(), nullable=True),
    sa.Column('begin_time', postgresql.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('bangumi_subject_id')
    )
    op.create_table('bangumi_data_season',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('year', sa.Integer(), nullable=False),
    sa.Column('month', sa.Integer(), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('year', 'month')
    )
    op.create_table('syoboi_quarter',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('year', sa.Integer(), nullable=False),
    sa.Column('quarter', sa.Integer(), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('year', 'quarter')
    )
    op.create_table('syoboi_title',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('bangumi_subject_id', sa.Integer(), nullable=True),
    sa.Column('name_ja', sa.Text(), nullable=False),
    sa.Column('premiere_date', sa.Date(), nullable=True),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('acgsecrets_season_anime',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('acgsecrets_season_id', sa.BigInteger(), nullable=False),
    sa.Column('acgsecrets_anime_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['acgsecrets_anime_id'], ['acgsecrets_anime.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['acgsecrets_season_id'], ['acgsecrets_season.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('acgsecrets_season_id', 'acgsecrets_anime_id')
    )
    op.create_table('bangumi_data_season_item',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('bangumi_data_season_id', sa.BigInteger(), nullable=False),
    sa.Column('bangumi_data_item_id', sa.BigInteger(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['bangumi_data_item_id'], ['bangumi_data_item.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['bangumi_data_season_id'], ['bangumi_data_season.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('bangumi_data_season_id', 'bangumi_data_item_id')
    )
    op.create_table('syoboi_quarter_title',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('syoboi_quarter_id', sa.BigInteger(), nullable=False),
    sa.Column('syoboi_title_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('created_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_time', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['syoboi_quarter_id'], ['syoboi_quarter.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['syoboi_title_id'], ['syoboi_title.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('syoboi_quarter_id', 'syoboi_title_id')
    )


def downgrade() -> None:
    op.drop_table('syoboi_quarter_title')
    op.drop_table('bangumi_data_season_item')
    op.drop_table('acgsecrets_season_anime')
    op.drop_table('syoboi_title')
    op.drop_table('syoboi_quarter')
    op.drop_table('bangumi_data_season')
    op.drop_table('bangumi_data_item')
    op.drop_table('acgsecrets_season')
    op.drop_table('acgsecrets_anime')
