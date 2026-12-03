"""add momentum_snapshots.score_decay and sentiment_shift

Two candidate factors for the backtest: the momentum score computed with recency
decay instead of a hard 30-day window, and the 7-day vs. prior-23-day change in
sentiment. Both nullable; they fill in on the next snapshot rebuild.

Revision ID: 017
Revises: 016
Create Date: 2026-11-26
"""
from alembic import op
import sqlalchemy as sa

revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None

_NEW = ("score_decay", "sentiment_shift")


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = _columns("momentum_snapshots")
    for name in _NEW:
        if name not in existing:
            op.add_column("momentum_snapshots", sa.Column(name, sa.Float, nullable=True))


def downgrade() -> None:
    existing = _columns("momentum_snapshots")
    for name in _NEW:
        if name in existing:
            op.drop_column("momentum_snapshots", name)
