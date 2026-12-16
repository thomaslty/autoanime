"""bangumi_data_item tmdb_id

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-16 05:23:11.254639
"""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('bangumi_data_item', sa.Column('tmdb_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('bangumi_data_item', 'tmdb_id')
