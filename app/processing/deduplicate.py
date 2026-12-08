"""Repère une même offre publiée sur plusieurs sources (ou republiée)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Job


def find_original(session: Session, fingerprint: str | None, job_id: uuid.UUID) -> Job | None:
    """Offre la plus ancienne de même empreinte, elle-même non marquée comme doublon.

    La première offre vue reste l'originale : les suivantes pointent vers elle.
    """
    if not fingerprint:
        return None
    stmt = (
        select(Job)
        .where(
            Job.fingerprint == fingerprint,
            Job.id != job_id,
            Job.duplicate_of_id.is_(None),
        )
        .order_by(Job.created_at, Job.id)
        .limit(1)
    )
    return session.scalars(stmt).first()


def mark_duplicate(session: Session, job: Job) -> bool:
    """Met à jour job.duplicate_of_id. Renvoie True si l'offre est un doublon."""
    original = find_original(session, job.fingerprint, job.id)
    job.duplicate_of_id = original.id if original else None
    return original is not None
