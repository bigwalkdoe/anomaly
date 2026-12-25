"""add compliance framework/control/mapping tables

Revision ID: 107d7b1cd3ac
Revises: 781faf32869b
Create Date: 2026-12-25 17:02:20.660066

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "107d7b1cd3ac"
down_revision: str | Sequence[str] | None = "781faf32869b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "compliance_frameworks",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("version", sa.String(64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("organization_id", "code", name="uq_framework_org_code"),
    )
    op.create_index(
        op.f("ix_compliance_frameworks_organization_id"),
        "compliance_frameworks",
        ["organization_id"],
        unique=False,
    )

    op.create_table(
        "compliance_controls",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("framework_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(128), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(128), nullable=True),
        sa.ForeignKeyConstraint(["framework_id"], ["compliance_frameworks.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("framework_id", "code", name="uq_control_framework_code"),
    )
    op.create_index(
        op.f("ix_compliance_controls_framework_id"),
        "compliance_controls",
        ["framework_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_compliance_controls_code"), "compliance_controls", ["code"], unique=False
    )

    op.create_table(
        "finding_control_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("control_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["finding_id"], ["findings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["control_id"], ["compliance_controls.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("finding_id", "control_id", name="uq_mapping_finding_control"),
    )
    op.create_index(
        op.f("ix_finding_control_mappings_finding_id"),
        "finding_control_mappings",
        ["finding_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_finding_control_mappings_control_id"),
        "finding_control_mappings",
        ["control_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("finding_control_mappings")
    op.drop_table("compliance_controls")
    op.drop_table("compliance_frameworks")
