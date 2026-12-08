"""lead version column, lost fields, stage log (S3-SALES-014)

Revision ID: 0002_lead_stage
Revises: 0001_baseline
Create Date: 2026-12-08

Adds the optimistic-lock counter to the existing lead table, the lost fields
used when a lead is marked lost, and the manual stage log written by the
POST /api/sales/leads/{id}/stage endpoint.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_lead_stage"
down_revision: Union[str, None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # version defaults to 1 so existing rows get a valid optimistic-lock baseline.
    op.add_column(
        "sales_leads",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("sales_leads", sa.Column("lost_reason_code", sa.String(32), nullable=True))
    op.add_column("sales_leads", sa.Column("lost_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "sales_leads", sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_index(
        "ix_sales_leads_scope_stage", "sales_leads", ["org_id", "site_id", "stage"]
    )
    op.create_table(
        "sales_stage_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sales_leads.id"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_stage", sa.String(20), nullable=False),
        sa.Column("to_stage", sa.String(20), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("actor_staff_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("lost_reason_code", sa.String(32), nullable=True),
        sa.Column("version_before", sa.Integer(), nullable=False),
        sa.Column("version_after", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_sales_stage_logs_lead", "sales_stage_logs", ["lead_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_sales_stage_logs_lead", table_name="sales_stage_logs")
    op.drop_table("sales_stage_logs")
    op.drop_index("ix_sales_leads_scope_stage", table_name="sales_leads")
    op.drop_column("sales_leads", "updated_by")
    op.drop_column("sales_leads", "lost_at")
    op.drop_column("sales_leads", "lost_reason_code")
    op.drop_column("sales_leads", "version")
