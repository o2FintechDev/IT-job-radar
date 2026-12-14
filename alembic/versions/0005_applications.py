"""applications: candidatures envoyées, avec copie de l'offre

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("applied_on", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="waiting", nullable=False),
        sa.Column("response_on", sa.Date(), nullable=True),
        sa.Column("interview_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("company", sa.Text(), nullable=True),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("region", sa.Text(), nullable=True),
        sa.Column("remote", sa.Text(), nullable=True),
        sa.Column("contract", sa.Text(), nullable=True),
        sa.Column("salary", sa.Text(), nullable=True),
        sa.Column("experience_required", sa.Integer(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("skill_score", sa.Float(), nullable=False),
        sa.Column("role_score", sa.Float(), nullable=False),
        sa.Column("experience_score", sa.Float(), nullable=False),
        sa.Column("location_score", sa.Float(), nullable=False),
        sa.Column("contract_score", sa.Float(), nullable=False),
        sa.Column("matched_skills", JSONB, nullable=False),
        sa.Column("missing_skills", JSONB, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name="fk_applications_candidate_id_candidates",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_applications_job_id_jobs", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_applications"),
        sa.UniqueConstraint("candidate_id", "job_id", name="uq_applications_candidate_job"),
    )
    op.create_index(
        "ix_applications_candidate_id_applied_on", "applications", ["candidate_id", "applied_on"]
    )
    # Offres déjà marquées « J'ai postulé » avant la création de cette table.
    op.execute(
        """
        INSERT INTO applications (
            id, candidate_id, job_id, applied_on, source, title, company, location, region,
            remote, contract, salary, experience_required, published_at, url, description,
            score, skill_score, role_score, experience_score, location_score, contract_score,
            matched_skills, missing_skills
        )
        SELECT gen_random_uuid(), m.candidate_id, j.id,
            (coalesce(m.decided_at, now()) AT TIME ZONE 'Europe/Paris')::date,
            j.source, j.title, j.company, j.location, j.region, j.remote, m.contract, j.salary,
            m.experience_required, j.published_at, j.url, j.description,
            m.score, m.skill_score, m.role_score, m.experience_score, m.location_score,
            m.contract_score, m.matched_skills, m.missing_skills
        FROM job_matches m JOIN jobs j ON j.id = m.job_id
        WHERE m.status = 'applied'
        """
    )


def downgrade() -> None:
    op.drop_index("ix_applications_candidate_id_applied_on", table_name="applications")
    op.drop_table("applications")
