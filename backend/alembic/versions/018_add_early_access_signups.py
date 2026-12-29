"""add early_access_signups

Emails left on the public landing page's "Request early access" form.

Revision ID: 018
Revises: 017
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app's create_all may have made the table already on a dev database.
    if sa.inspect(op.get_bind()).has_table("early_access_signups"):
        return
    op.create_table(
        "early_access_signups",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime),
    )


def downgrade() -> None:
    op.drop_table("early_access_signups")
