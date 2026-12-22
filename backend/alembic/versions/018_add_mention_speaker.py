"""add speaker columns to stock_mentions

Who made each remark (name, role, company), and whether it is an executive talking
about their own company, which momentum scoring weights differently. Existing mentions
keep NULL speakers and is_executive_remark = false, so their scores don't change until
a source is reprocessed.

Revision ID: 018
Revises: 017
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa

revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None

_TEXT = ("speaker_name", "speaker_role", "speaker_company")
_FLAG = "is_executive_remark"


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = _columns("stock_mentions")
    for name in _TEXT:
        if name not in existing:
            op.add_column("stock_mentions", sa.Column(name, sa.Text, nullable=True))
    if _FLAG not in existing:
        op.add_column("stock_mentions", sa.Column(_FLAG, sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade() -> None:
    existing = _columns("stock_mentions")
    for name in (*_TEXT, _FLAG):
        if name in existing:
            op.drop_column("stock_mentions", name)
