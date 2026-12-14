import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from app.db.models import Candidate, CandidateSkill, DataQualityIssue, Job


class CandidateRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, **fields: Any) -> Candidate:
        candidate = Candidate(**fields)
        self.session.add(candidate)
        self.session.flush()
        return candidate

    def get(self, candidate_id: uuid.UUID) -> Candidate | None:
        return self.session.get(Candidate, candidate_id)

    def add_skill(
        self,
        candidate_id: uuid.UUID,
        *,
        skill: str,
        skill_normalized: str,
        source: str,
        confidence: float = 1.0,
    ) -> CandidateSkill:
        item = CandidateSkill(
            candidate_id=candidate_id,
            skill=skill,
            skill_normalized=skill_normalized,
            source=source,
            confidence=confidence,
        )
        self.session.add(item)
        self.session.flush()
        return item

    def list_skills(self, candidate_id: uuid.UUID) -> list[CandidateSkill]:
        stmt = (
            select(CandidateSkill)
            .where(CandidateSkill.candidate_id == candidate_id)
            .order_by(CandidateSkill.skill_normalized)
        )
        return list(self.session.scalars(stmt))


@dataclass(frozen=True, slots=True)
class JobFilters:
    source: str | None = None
    region: str | None = None
    contract_type: str | None = None
    remote: str | None = None
    quality_status: str | None = None
    include_duplicates: bool = True
    exclude_invalid: bool = False


def _apply_filters(stmt: Select[Any], filters: JobFilters | None) -> Select[Any]:
    if filters is None:
        return stmt
    for column, value in (
        (Job.source, filters.source),
        (Job.region, filters.region),
        (Job.contract_type, filters.contract_type),
        (Job.remote, filters.remote),
        (Job.quality_status, filters.quality_status),
    ):
        if value is not None:
            stmt = stmt.where(column == value)
    if not filters.include_duplicates:
        stmt = stmt.where(Job.duplicate_of_id.is_(None))
    if filters.exclude_invalid:
        stmt = stmt.where(Job.quality_status != "invalid")
    return stmt


class JobRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, job_id: uuid.UUID) -> Job | None:
        return self.session.get(Job, job_id)

    def get_by_source(self, source: str, source_job_id: str) -> Job | None:
        stmt = select(Job).where(Job.source == source, Job.source_job_id == source_job_id)
        return self.session.scalars(stmt).first()

    def upsert(self, source: str, source_job_id: str, **fields: Any) -> Job:
        """Crée l'offre, ou la met à jour si (source, source_job_id) existe déjà."""
        job = self.get_by_source(source, source_job_id)
        if job is None:
            job = Job(source=source, source_job_id=source_job_id, **fields)
            self.session.add(job)
        else:
            for name, value in fields.items():
                setattr(job, name, value)
        self.session.flush()
        return job

    def list_jobs(
        self, *, limit: int = 20, offset: int = 0, filters: JobFilters | None = None
    ) -> list[Job]:
        stmt = (
            _apply_filters(select(Job), filters)
            .order_by(Job.published_at.desc().nulls_last(), Job.id)
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt))

    def count(self, filters: JobFilters | None = None) -> int:
        stmt = _apply_filters(select(func.count()).select_from(Job), filters)
        return self.session.scalar(stmt) or 0


class DataQualityRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(
        self,
        *,
        entity_type: str,
        entity_id: str,
        issue_type: str,
        message: str,
        severity: str = "warning",
    ) -> DataQualityIssue:
        issue = DataQualityIssue(
            entity_type=entity_type,
            entity_id=entity_id,
            issue_type=issue_type,
            message=message,
            severity=severity,
        )
        self.session.add(issue)
        self.session.flush()
        return issue

    def clear(self, *, entity_type: str, entity_id: str) -> None:
        """Supprime les anomalies d'une entité (avant de la contrôler à nouveau)."""
        self.session.execute(
            delete(DataQualityIssue).where(
                DataQualityIssue.entity_type == entity_type,
                DataQualityIssue.entity_id == entity_id,
            )
        )
