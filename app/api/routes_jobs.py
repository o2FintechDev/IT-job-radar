import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.db.repositories import JobFilters, JobRepository
from app.db.session import get_db

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    title: str
    company: str | None
    location: str | None
    region: str | None
    remote: str | None
    contract_type: str | None
    experience_required: int | None
    salary: str | None
    published_at: datetime | None
    url: str | None
    quality_status: str
    duplicate_of_id: uuid.UUID | None


class JobDetail(JobSummary):
    source_job_id: str
    description: str


class JobPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[JobSummary]


@router.get("", response_model=JobPage)
def list_jobs(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    source: str | None = None,
    region: str | None = None,
    contract_type: str | None = None,
    remote: str | None = None,
    include_duplicates: bool = False,
    include_invalid: bool = False,
) -> JobPage:
    """Offres les plus récentes. Par défaut : sans doublons ni offres invalides."""
    repo = JobRepository(db)
    filters = JobFilters(
        source=source,
        region=region,
        contract_type=contract_type,
        remote=remote,
        include_duplicates=include_duplicates,
        exclude_invalid=not include_invalid,
    )
    items = repo.list_jobs(limit=limit, offset=offset, filters=filters)
    return JobPage(
        total=repo.count(filters),
        limit=limit,
        offset=offset,
        items=[JobSummary.model_validate(job) for job in items],
    )


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: uuid.UUID, db: Annotated[Session, Depends(get_db)]) -> JobDetail:
    job = JobRepository(db).get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Offre introuvable")
    return JobDetail.model_validate(job)
