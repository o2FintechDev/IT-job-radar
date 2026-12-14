"""candidates: profil maître en JSON et empreinte du CV

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "candidates",
        sa.Column(
            "profile",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
    )
    op.add_column("candidates", sa.Column("cv_filename", sa.Text(), nullable=True))
    op.add_column("candidates", sa.Column("cv_sha256", sa.Text(), nullable=True))
    op.add_column(
        "candidates", sa.Column("cv_uploaded_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("candidates", "cv_uploaded_at")
    op.drop_column("candidates", "cv_sha256")
    op.drop_column("candidates", "cv_filename")
    op.drop_column("candidates", "profile")
