"""job_matches: offres proposées chaque jour et réponse ; jobs.closed_at

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_job_matches_candidate_id_proposed_on"


def upgrade() -> None:
    op.add_column("jobs", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "job_matches",
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column("job_matches", sa.Column("contract", sa.Text(), nullable=True))
    op.add_column("job_matches", sa.Column("experience_required", sa.Integer(), nullable=True))
    op.add_column("job_matches", sa.Column("proposed_on", sa.Date(), nullable=True))
    op.add_column(
        "job_matches", sa.Column("status", sa.Text(), server_default="new", nullable=False)
    )
    op.add_column("job_matches", sa.Column("rejection_reason", sa.Text(), nullable=True))
    op.add_column(
        "job_matches", sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(INDEX, "job_matches", ["candidate_id", "proposed_on"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name="job_matches")
    for column in (
        "decided_at",
        "rejection_reason",
        "status",
        "proposed_on",
        "experience_required",
        "contract",
        "warnings",
    ):
        op.drop_column("job_matches", column)
    op.drop_column("jobs", "closed_at")
