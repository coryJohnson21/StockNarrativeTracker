"""add stories, stock_mentions.story_id, and alert_events

A story groups every mention of one underlying development (an earnings report,
a CEO leaving, a deal) across outlets. alert_events is the in-app notification
feed: stories that start spreading, signal changes and divergences.

Revision ID: 016
Revises: 015
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB
from pgvector.sqlalchemy import Vector

revision = "016"
down_revision = "015"
branch_labels = None
depends_on = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    tables = _tables()
    if "stories" not in tables:
        op.create_table(
            "stories",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("stock_id", UUID(as_uuid=True), sa.ForeignKey("stocks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("headline", sa.Text, nullable=False),
            sa.Column("kind", sa.String(12), nullable=True),
            sa.Column("centroid", Vector(1536), nullable=False),
            sa.Column("centroid_n", sa.Integer, nullable=False, server_default="1"),
            sa.Column("reviewed_at", sa.DateTime, nullable=True),
            sa.Column("created_at", sa.DateTime, nullable=True),
        )
        op.create_index("ix_stories_stock_id", "stories", ["stock_id"])

    if "story_id" not in _columns("stock_mentions"):
        op.add_column(
            "stock_mentions",
            sa.Column("story_id", UUID(as_uuid=True), sa.ForeignKey("stories.id", ondelete="SET NULL"), nullable=True),
        )
        op.create_index("ix_stock_mentions_story_id", "stock_mentions", ["story_id"])

    if "alert_events" not in tables:
        op.create_table(
            "alert_events",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("severity", sa.String(10), nullable=False),
            sa.Column("stock_id", UUID(as_uuid=True), sa.ForeignKey("stocks.id", ondelete="CASCADE"), nullable=True),
            sa.Column("story_id", UUID(as_uuid=True), sa.ForeignKey("stories.id", ondelete="SET NULL"), nullable=True),
            sa.Column("title", sa.Text, nullable=False),
            sa.Column("detail", sa.Text, nullable=True),
            sa.Column("metrics", JSONB, nullable=True),
            sa.Column("dedupe_key", sa.String(200), nullable=False, unique=True),
            sa.Column("event_at", sa.DateTime, nullable=False),
            sa.Column("created_at", sa.DateTime, nullable=True),
            sa.Column("read_at", sa.DateTime, nullable=True),
        )
        op.create_index("ix_alert_events_event_at", "alert_events", ["event_at"])
        op.create_index("ix_alert_events_stock_id", "alert_events", ["stock_id"])


def downgrade() -> None:
    tables = _tables()
    if "alert_events" in tables:
        op.drop_table("alert_events")
    if "story_id" in _columns("stock_mentions"):
        op.drop_index("ix_stock_mentions_story_id", table_name="stock_mentions")
        op.drop_column("stock_mentions", "story_id")
    if "stories" in tables:
        op.drop_table("stories")
