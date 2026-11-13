"""add ingestion_settings

Per-platform pause switch for the scheduled Reddit and X pollers, so ingestion
(and its extraction spend) can be stopped without unsubscribing from feeds.

Revision ID: 015
Revises: 014
Create Date: 2026-11-13
"""
from alembic import op
import sqlalchemy as sa

revision = "015"
down_revision = "014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "ingestion_settings" not in inspector.get_table_names():
        op.create_table(
            "ingestion_settings",
            sa.Column("platform", sa.String(20), primary_key=True),
            sa.Column("paused", sa.Boolean, nullable=False, server_default="false"),
            sa.Column("updated_at", sa.DateTime, nullable=True),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "ingestion_settings" in inspector.get_table_names():
        op.drop_table("ingestion_settings")
