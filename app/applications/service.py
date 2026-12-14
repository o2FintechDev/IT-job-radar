"""Suivi des candidatures : enregistrement, mise à jour et retrait."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Application, JobMatch
from app.matching.requirements import offer_region
from app.matching.selection import today_in_paris

# Étapes qui supposent une réponse de l'employeur.
ANSWERED = frozenset({"replied", "interview", "offer", "refused"})
_FROM_JOB = ("source", "title", "company", "location", "remote", "salary", "published_at", "url")
_FROM_MATCH = (
    "contract", "experience_required", "score", "skill_score", "role_score", "experience_score",
    "location_score", "contract_score", "matched_skills", "missing_skills",
)  # fmt: skip


class ApplicationError(ValueError):
    """Dates incohérentes (message destiné à l'utilisateur)."""


def record_application(
    session: Session, match: JobMatch, applied_on: date | None = None
) -> Application:
    """Copie l'offre dans les candidatures. Sans effet si elle y est déjà."""
    existing = session.scalars(
        select(Application).where(
            Application.candidate_id == match.candidate_id, Application.job_id == match.job_id
        )
    ).first()
    if existing is not None:
        return existing
    job = match.job
    application = Application(
        candidate_id=match.candidate_id,
        job_id=job.id,
        applied_on=applied_on or today_in_paris(),
        description=job.description,
        region=job.region or offer_region(job.title, job.location),
        **{name: getattr(job, name) for name in _FROM_JOB},
        **{name: getattr(match, name) for name in _FROM_MATCH},
    )
    session.add(application)
    session.flush()
    return application


def list_applications(session: Session, candidate_id: uuid.UUID) -> list[Application]:
    """De la plus ancienne à la plus récente."""
    stmt = (
        select(Application)
        .where(Application.candidate_id == candidate_id)
        .order_by(Application.applied_on, Application.created_at)
    )
    return list(session.scalars(stmt))


def update_application(
    application: Application, changes: dict[str, Any], today: date | None = None
) -> None:
    """Applique les champs fournis et complète les dates qui découlent de l'étape."""
    today = today or today_in_paris()
    values = {
        name: changes.get(name, getattr(application, name))
        for name in ("applied_on", "status", "response_on", "interview_on", "notes")
    }
    if "status" in changes:
        if values["status"] == "waiting":
            values["response_on"] = values["interview_on"] = None
        elif values["status"] in ANSWERED and values["response_on"] is None:
            values["response_on"] = today
        if values["status"] == "interview" and values["interview_on"] is None:
            values["interview_on"] = today
    elif values["status"] == "waiting":
        if values["interview_on"]:
            values["status"] = "interview"
            values["response_on"] = values["response_on"] or min(today, values["interview_on"])
        elif values["response_on"]:
            values["status"] = "replied"

    if values["applied_on"] is None or values["applied_on"] > today:
        raise ApplicationError("La date de candidature ne peut pas être dans le futur.")
    if values["response_on"] and not values["applied_on"] <= values["response_on"] <= today:
        raise ApplicationError(
            "La date de réponse doit être comprise entre ta candidature et aujourd'hui."
        )
    if values["interview_on"] and values["interview_on"] < values["applied_on"]:
        raise ApplicationError("L'entretien ne peut pas précéder ta candidature.")
    for name, value in values.items():
        setattr(application, name, value)


def remove_application(session: Session, application: Application) -> None:
    """Annule une candidature enregistrée par erreur : l'offre redevient « Ça m'intéresse »."""
    match = session.scalars(
        select(JobMatch).where(
            JobMatch.candidate_id == application.candidate_id,
            JobMatch.job_id == application.job_id,
        )
    ).first()
    if match is not None:
        match.status = "interested"
    session.delete(application)
