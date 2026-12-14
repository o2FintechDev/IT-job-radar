"""API des candidatures : liste, suivi et indicateurs."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.applications.analytics import analyze, days_waiting, response_delay
from app.applications.service import (
    ApplicationError,
    list_applications,
    remove_application,
    update_application,
)
from app.config import get_settings
from app.db.models import Application
from app.db.session import get_db
from app.ingestion.offer_page import is_manual, source_label
from app.matching.selection import today_in_paris
from app.profile.service import ProfileStore

router = APIRouter(prefix="/applications", tags=["applications"])

Db = Annotated[Session, Depends(get_db)]

ApplicationStatus = Literal["waiting", "replied", "interview", "offer", "refused", "withdrawn"]


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    applied_on: date
    status: ApplicationStatus
    response_on: date | None
    interview_on: date | None
    notes: str | None
    source: str
    source_label: str = ""
    manual: bool = False
    title: str
    company: str | None
    location: str | None
    region: str | None
    remote: str | None
    contract: str | None
    salary: str | None
    experience_required: int | None
    published_at: datetime | None
    url: str | None
    description: str
    score: float
    skill_score: float
    role_score: float
    experience_score: float
    location_score: float
    contract_score: float
    matched_skills: list[str]
    missing_skills: list[str]
    # Calculés : jours d'attente (si pas de réponse) ou délai de réponse.
    days_waiting: int | None = None
    response_delay: int | None = None
    to_follow_up: bool = False


class ApplicationUpdate(BaseModel):
    """Seuls les champs envoyés sont modifiés."""

    applied_on: date | None = None
    status: ApplicationStatus = "waiting"
    response_on: date | None = None
    interview_on: date | None = None
    notes: str | None = Field(None, max_length=5000)


def _out(application: Application) -> ApplicationOut:
    result = ApplicationOut.model_validate(application)
    result.source_label = source_label(application.source)
    result.manual = is_manual(application.source)
    result.days_waiting = days_waiting(application, today_in_paris())
    result.response_delay = response_delay(application)
    result.to_follow_up = (result.days_waiting or 0) >= get_settings().follow_up_days
    return result


def _all(db: Session) -> list[Application]:
    candidate = ProfileStore(db).candidate()
    return list_applications(db, candidate.id) if candidate else []


def _get(db: Session, application_id: uuid.UUID) -> Application:
    application = db.get(Application, application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Candidature introuvable")
    return application


@router.get("", response_model=list[ApplicationOut])
def get_applications(db: Db) -> list[ApplicationOut]:
    """Toutes les candidatures, de la plus ancienne à la plus récente."""
    return [_out(application) for application in _all(db)]


@router.get("/stats")
def get_stats(db: Db) -> dict[str, Any]:
    """Indicateurs de l'onglet « Analyse »."""
    return analyze(_all(db), today_in_paris(), follow_up_days=get_settings().follow_up_days)


@router.patch("/{application_id}", response_model=ApplicationOut)
def patch_application(
    db: Db, application_id: uuid.UUID, update: ApplicationUpdate
) -> ApplicationOut:
    application = _get(db, application_id)
    try:
        update_application(application, update.model_dump(exclude_unset=True))
    except ApplicationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return _out(application)


@router.delete("/{application_id}", status_code=204, response_model=None)
def delete_application(db: Db, application_id: uuid.UUID) -> None:
    """Retire une candidature enregistrée par erreur."""
    remove_application(db, _get(db, application_id))
    db.commit()
