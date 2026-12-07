"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-04
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _updated_at() -> sa.Column:
    return sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=True),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("years_of_experience", sa.Integer(), nullable=True),
        sa.Column("current_title", sa.Text(), nullable=True),
        sa.Column("desired_roles", JSONB, nullable=False),
        sa.Column("education", JSONB, nullable=False),
        sa.Column("languages", JSONB, nullable=False),
        sa.Column("preferred_contract", JSONB, nullable=False),
        sa.Column("remote_preference", sa.Text(), nullable=True),
        sa.Column("sectors", JSONB, nullable=False),
        sa.Column("raw_cv_text", sa.Text(), nullable=True),
        _created_at(),
        _updated_at(),
        sa.PrimaryKeyConstraint("id", name="pk_candidates"),
    )

    op.create_table(
        "candidate_skills",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("skill", sa.Text(), nullable=False),
        sa.Column("skill_normalized", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name="fk_candidate_skills_candidate_id_candidates",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_candidate_skills"),
        sa.UniqueConstraint(
            "candidate_id", "skill_normalized", name="uq_candidate_skills_candidate_skill"
        ),
    )
    op.create_index(
        "ix_candidate_skills_skill_normalized", "candidate_skills", ["skill_normalized"]
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_job_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("title_normalized", sa.Text(), nullable=False),
        sa.Column("company", sa.Text(), nullable=True),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("region", sa.Text(), nullable=True),
        sa.Column("remote", sa.Text(), nullable=True),
        sa.Column("contract_type", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("salary", sa.Text(), nullable=True),
        sa.Column("experience_required", sa.Integer(), nullable=True),
        sa.Column("category", JSONB, nullable=False),
        sa.Column("quality_status", sa.Text(), nullable=False),
        sa.Column("raw_payload", JSONB, nullable=False),
        _created_at(),
        _updated_at(),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
        sa.UniqueConstraint("source", "source_job_id", name="uq_jobs_source_source_job_id"),
    )
    op.create_index("ix_jobs_published_at", "jobs", ["published_at"])
    op.create_index("ix_jobs_region", "jobs", ["region"])
    op.create_index("ix_jobs_contract_type", "jobs", ["contract_type"])
    op.create_index("ix_jobs_category", "jobs", ["category"], postgresql_using="gin")

    op.create_table(
        "job_skills",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("skill", sa.Text(), nullable=False),
        sa.Column("skill_normalized", sa.Text(), nullable=False),
        sa.Column("requirement_type", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_job_skills_job_id_jobs", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_skills"),
        sa.UniqueConstraint("job_id", "skill_normalized", name="uq_job_skills_job_skill"),
    )
    op.create_index("ix_job_skills_skill_normalized", "job_skills", ["skill_normalized"])

    op.create_table(
        "job_matches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("skill_score", sa.Float(), nullable=False),
        sa.Column("experience_score", sa.Float(), nullable=False),
        sa.Column("location_score", sa.Float(), nullable=False),
        sa.Column("role_score", sa.Float(), nullable=False),
        sa.Column("contract_score", sa.Float(), nullable=False),
        sa.Column("matched_skills", JSONB, nullable=False),
        sa.Column("missing_skills", JSONB, nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name="fk_job_matches_candidate_id_candidates",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_job_matches_job_id_jobs", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_matches"),
        sa.UniqueConstraint("candidate_id", "job_id", name="uq_job_matches_candidate_job"),
    )
    op.create_index(
        "ix_job_matches_candidate_id_score", "job_matches", ["candidate_id", "score"]
    )

    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("tools_used", JSONB, nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name="fk_agent_runs_candidate_id_candidates",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_agent_runs"),
    )

    op.create_table(
        "data_quality_issues",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("issue_type", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_data_quality_issues"),
    )
    op.create_index(
        "ix_data_quality_issues_entity", "data_quality_issues", ["entity_type", "entity_id"]
    )


def downgrade() -> None:
    op.drop_table("data_quality_issues")
    op.drop_table("agent_runs")
    op.drop_table("job_matches")
    op.drop_table("job_skills")
    op.drop_table("jobs")
    op.drop_table("candidate_skills")
    op.drop_table("candidates")