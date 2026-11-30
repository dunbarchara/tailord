"""add job_chunks.classification

Revision ID: c7d8e9f0a1b2
Revises: a5b6c7d8e9f0
Create Date: 2026-11-30

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c7d8e9f0a1b2"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("job_chunks", sa.Column("classification", postgresql.JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("job_chunks", "classification")
