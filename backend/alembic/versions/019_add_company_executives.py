"""add company_executives

Key executives per watchlist company, searched for by name in podcast directories.

Revision ID: 019
Revises: 018
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None

_TABLE = "company_executives"


def _exists() -> bool:
    return _TABLE in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _exists():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("stock_id", UUID(as_uuid=True), sa.ForeignKey("stocks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("role", sa.String(300), nullable=True),
        sa.Column("refreshed_at", sa.DateTime, nullable=True),
        sa.Column("last_searched_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("stock_id", "name", name="uq_company_executives_stock_name"),
    )


def downgrade() -> None:
    if _exists():
        op.drop_table(_TABLE)
