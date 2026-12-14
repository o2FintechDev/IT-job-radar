"""jobs: url, fingerprint et duplicate_of_id (ingestion multi-sources)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("url", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("fingerprint", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("duplicate_of_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_jobs_duplicate_of_id_jobs",
        "jobs",
        "jobs",
        ["duplicate_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_jobs_fingerprint", "jobs", ["fingerprint"])
    op.create_index("ix_jobs_duplicate_of_id", "jobs", ["duplicate_of_id"])


def downgrade() -> None:
    op.drop_index("ix_jobs_duplicate_of_id", table_name="jobs")
    op.drop_index("ix_jobs_fingerprint", table_name="jobs")
    op.drop_constraint("fk_jobs_duplicate_of_id_jobs", "jobs", type_="foreignkey")
    op.drop_column("jobs", "duplicate_of_id")
    op.drop_column("jobs", "fingerprint")
    op.drop_column("jobs", "url")
