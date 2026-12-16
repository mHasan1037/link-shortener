"""add click event id for consumer deduplication

Revision ID: c82a1f9d6b10
Revises: 4c03b9d6e212
Create Date: 2026-12-13

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c82a1f9d6b10"
down_revision: str | Sequence[str] | None = "4c03b9d6e212"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Backfill existing rows before enforcing the unique, non-null event ID.
    op.alter_column(
        "clicks",
        "ip_address",
        existing_type=sa.String(length=45),
        type_=sa.String(length=64),
        existing_nullable=True,
    )
    op.add_column("clicks", sa.Column("event_id", sa.String(length=36), nullable=True))
    op.execute("UPDATE clicks SET event_id = 'legacy-' || id::text WHERE event_id IS NULL")
    op.alter_column("clicks", "event_id", nullable=False)
    op.create_unique_constraint("uq_clicks_event_id", "clicks", ["event_id"])


def downgrade() -> None:
    op.drop_constraint("uq_clicks_event_id", "clicks", type_="unique")
    op.drop_column("clicks", "event_id")
    op.alter_column(
        "clicks",
        "ip_address",
        existing_type=sa.String(length=64),
        type_=sa.String(length=45),
        existing_nullable=True,
    )
