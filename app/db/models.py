import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UpdatedAtMixin:
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Candidate(CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "candidates"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    full_name: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    years_of_experience: Mapped[int | None] = mapped_column(Integer)
    current_title: Mapped[str | None] = mapped_column(Text)
    desired_roles: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    education: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    languages: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    preferred_contract: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    remote_preference: Mapped[str | None] = mapped_column(Text)
    sectors: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    raw_cv_text: Mapped[str | None] = mapped_column(Text)
    # Profil maître complet (app.profile.schema.CandidateProfile), en JSON.
    profile: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    cv_filename: Mapped[str | None] = mapped_column(Text)
    # Empreinte du dernier CV analysé : le même fichier n'est pas réanalysé.
    cv_sha256: Mapped[str | None] = mapped_column(Text)
    cv_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    skills: Mapped[list["CandidateSkill"]] = relationship(
        back_populates="candidate", cascade="all, delete-orphan", passive_deletes=True
    )
    matches: Mapped[list["JobMatch"]] = relationship(
        back_populates="candidate", cascade="all, delete-orphan", passive_deletes=True
    )


class CandidateSkill(CreatedAtMixin, Base):
    __tablename__ = "candidate_skills"
    __table_args__ = (
        UniqueConstraint(
            "candidate_id", "skill_normalized", name="uq_candidate_skills_candidate_skill"
        ),
        Index("ix_candidate_skills_skill_normalized", "skill_normalized"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    skill: Mapped[str] = mapped_column(Text)
    skill_normalized: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)

    candidate: Mapped["Candidate"] = relationship(back_populates="skills")


class Job(CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source", "source_job_id", name="uq_jobs_source_source_job_id"),
        Index("ix_jobs_published_at", "published_at"),
        Index("ix_jobs_region", "region"),
        Index("ix_jobs_contract_type", "contract_type"),
        Index("ix_jobs_category", "category", postgresql_using="gin"),
        Index("ix_jobs_fingerprint", "fingerprint"),
        Index("ix_jobs_duplicate_of_id", "duplicate_of_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(Text)
    source_job_id: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    title_normalized: Mapped[str] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    remote: Mapped[str | None] = mapped_column(Text)
    contract_type: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    description: Mapped[str] = mapped_column(Text)
    salary: Mapped[str | None] = mapped_column(Text)
    experience_required: Mapped[int | None] = mapped_column(Integer)
    category: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    quality_status: Mapped[str] = mapped_column(Text, default="pending")
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Lien vers l'annonce d'origine.
    url: Mapped[str | None] = mapped_column(Text)
    # Empreinte titre + entreprise + région (voir app.processing.clean_jobs.fingerprint).
    fingerprint: Mapped[str | None] = mapped_column(Text)
    # Renseigné si la même offre a déjà été vue (autre source ou republication).
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL")
    )
    # Renseigné quand le lien de l'annonce ne mène plus à l'offre (pourvue, dépubliée).
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    skills: Mapped[list["JobSkill"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", passive_deletes=True
    )
    matches: Mapped[list["JobMatch"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", passive_deletes=True
    )


class JobSkill(CreatedAtMixin, Base):
    __tablename__ = "job_skills"
    __table_args__ = (
        UniqueConstraint("job_id", "skill_normalized", name="uq_job_skills_job_skill"),
        Index("ix_job_skills_skill_normalized", "skill_normalized"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    skill: Mapped[str] = mapped_column(Text)
    skill_normalized: Mapped[str] = mapped_column(Text)
    requirement_type: Mapped[str] = mapped_column(Text, default="required")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)

    job: Mapped["Job"] = relationship(back_populates="skills")


class JobMatch(Base):
    """Offre proposée au candidat, avec le détail de sa note et la réponse donnée."""

    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("candidate_id", "job_id", name="uq_job_matches_candidate_job"),
        Index("ix_job_matches_candidate_id_score", "candidate_id", "score"),
        Index("ix_job_matches_candidate_id_proposed_on", "candidate_id", "proposed_on"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    score: Mapped[float] = mapped_column(Float)
    skill_score: Mapped[float] = mapped_column(Float)
    experience_score: Mapped[float] = mapped_column(Float)
    location_score: Mapped[float] = mapped_column(Float)
    role_score: Mapped[float] = mapped_column(Float)
    contract_score: Mapped[float] = mapped_column(Float)
    matched_skills: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    missing_skills: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    explanation: Mapped[str] = mapped_column(Text, default="")
    rank: Mapped[int | None] = mapped_column(Integer)
    # Points à vérifier : informations absentes de l'annonce, exigence un peu haute.
    warnings: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    # Lus dans l'annonce quand la source ne les fournit pas.
    contract: Mapped[str | None] = mapped_column(Text)
    experience_required: Mapped[int | None] = mapped_column(Integer)
    proposed_on: Mapped[date | None] = mapped_column(Date)
    # new | interested | rejected | applied
    status: Mapped[str] = mapped_column(Text, default="new", server_default="new")
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    candidate: Mapped["Candidate"] = relationship(back_populates="matches")
    job: Mapped["Job"] = relationship(back_populates="matches")


class Application(CreatedAtMixin, UpdatedAtMixin, Base):
    """Candidature envoyée, avec une copie de l'offre : l'annonce peut disparaître ensuite."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("candidate_id", "job_id", name="uq_applications_candidate_job"),
        Index("ix_applications_candidate_id_applied_on", "candidate_id", "applied_on"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))

    # --- Suivi ---
    applied_on: Mapped[date] = mapped_column(Date)
    # waiting | replied | interview | offer | refused | withdrawn
    status: Mapped[str] = mapped_column(Text, default="waiting", server_default="waiting")
    # Première réponse de l'employeur, quelle qu'elle soit.
    response_on: Mapped[date | None] = mapped_column(Date)
    interview_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)

    # --- Copie de l'offre au moment de la candidature ---
    source: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    remote: Mapped[str | None] = mapped_column(Text)
    contract: Mapped[str | None] = mapped_column(Text)
    salary: Mapped[str | None] = mapped_column(Text)
    experience_required: Mapped[int | None] = mapped_column(Integer)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    url: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    score: Mapped[float] = mapped_column(Float)
    skill_score: Mapped[float] = mapped_column(Float)
    role_score: Mapped[float] = mapped_column(Float)
    experience_score: Mapped[float] = mapped_column(Float)
    location_score: Mapped[float] = mapped_column(Float)
    contract_score: Mapped[float] = mapped_column(Float)
    matched_skills: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    missing_skills: Mapped[list[Any]] = mapped_column(JSONB, default=list)


class SkippedOffer(CreatedAtMixin, Base):
    """Offre lue puis écartée (hors de France, trop ancienne) : inutile de la relire."""

    __tablename__ = "skipped_offers"

    source: Mapped[str] = mapped_column(Text, primary_key=True)
    source_job_id: Mapped[str] = mapped_column(Text, primary_key=True)


class AgentRun(CreatedAtMixin, Base):
    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidates.id", ondelete="SET NULL")
    )
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text)
    tools_used: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    model_name: Mapped[str] = mapped_column(Text, default="unknown")
    tokens_used: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="pending")


class DataQualityIssue(CreatedAtMixin, Base):
    __tablename__ = "data_quality_issues"
    __table_args__ = (Index("ix_data_quality_issues_entity", "entity_type", "entity_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    entity_type: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[str] = mapped_column(Text)
    issue_type: Mapped[str] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text, default="warning")
