"""add tailorings.scoring_pipeline

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-12-03

"""

import sqlalchemy as sa
from alembic import op

revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tailorings", sa.Column("scoring_pipeline", sa.String(10), nullable=True))


def downgrade() -> None:
    op.drop_column("tailorings", "scoring_pipeline")
