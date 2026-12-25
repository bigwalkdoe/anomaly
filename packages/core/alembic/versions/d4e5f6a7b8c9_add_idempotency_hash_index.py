"""add index on runs.idempotency_key_hash

Revision ID: d4e5f6a7b8c9
Revises: b2c3d4e5f6a7
Create Date: 2026-12-24 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX_NAME = "ix_runs_idempotency_key_hash"


def _has_index(bind, table: str, name: str) -> bool:
    if not sa.inspect(bind).has_table(table):
        return False
    return any(idx["name"] == name for idx in sa.inspect(bind).get_indexes(table))


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("runs"):
        return
    if not _has_index(bind, "runs", _INDEX_NAME):
        op.create_index(_INDEX_NAME, "runs", ["idempotency_key_hash"])


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("runs"):
        return
    if _has_index(bind, "runs", _INDEX_NAME):
        op.drop_index(_INDEX_NAME, table_name="runs")
