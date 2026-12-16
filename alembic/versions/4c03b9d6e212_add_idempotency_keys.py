"""add idempotency keys

Revision ID: 4c03b9d6e212
Revises: 10aac28ae856
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "4c03b9d6e212"
down_revision: str | Sequence[str] | None = "10aac28ae856"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_idempotency_user_key", "idempotency_keys", ["user_id", "key"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_idempotency_user_key", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
