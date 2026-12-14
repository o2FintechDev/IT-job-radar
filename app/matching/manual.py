"""Offres ajoutées par l'utilisateur : lecture, enregistrement et note."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, date, datetime, time

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.applications.service import record_application
from app.db.models import Job, JobMatch
from app.ingestion.base import RawJob
from app.ingestion.offer_page import (
    OfferDraft,
    TextNeededError,
    clean_url,
    download_page,
    is_manual,
    manual_source,
    page_text,
    read_job_posting,
)
from app.matching.scorer import Candidate, score_job
from app.matching.selection import proposals, same_offer_key, to_match, today_in_paris
from app.processing.categorize import categorize
from app.processing.clean_jobs import normalize_job
from app.profile.llm import LlmError, ProfileLlm
from app.profile.schema import CandidateProfile

# En dessous, la page ne contient pas l'annonce (contenu chargé par du JavaScript).
MIN_TEXT = 200
# Classées après les offres choisies par l'application.
MANUAL_RANK = 100
_POSTAL_CODE = re.compile(r"\b\d{5}\b")


class DuplicateOfferError(RuntimeError):
    """Offre déjà connue (message destiné à l'utilisateur)."""


def _find_by_url(session: Session, url: str) -> Job | None:
    stmt = select(Job).where(or_(Job.url == url, Job.url.startswith(f"{url}?", autoescape=True)))
    return session.scalars(stmt).first()


def _text_id(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:32]


def _find_by_text(session: Session, text: str) -> Job | None:
    """Offre déjà ajoutée sans lien, avec exactement le même texte."""
    stmt = select(Job).where(Job.source == manual_source(None), Job.source_job_id == _text_id(text))
    return session.scalars(stmt).first()


def _from_text(llm: ProfileLlm, text: str, url: str | None) -> OfferDraft:
    try:
        draft = llm.read_offer(text)
    except LlmError:
        draft = OfferDraft(description=text)  # l'utilisateur complète les champs à la main
    draft.url = url
    return draft


def prepare_draft(
    session: Session, llm: ProfileLlm, url: str | None, text: str | None
) -> OfferDraft:
    """Remplit les champs à partir du texte collé, sinon à partir du lien."""
    url = clean_url(url) if url and url.strip() else None
    text = (text or "").strip()
    if text:
        return _from_text(llm, text, url)
    if url is None:
        raise TextNeededError("Colle un lien ou le texte de l'annonce.")

    if job := _find_by_url(session, url):
        # Déjà collectée : inutile de relire le site.
        return OfferDraft(
            url=job.url,
            title=job.title,
            company=job.company,
            location=job.location,
            contract=job.contract_type,
            salary=job.salary,
            published_on=job.published_at.date() if job.published_at else None,
            description=job.description,
        )
    _, html = download_page(url)
    if draft := read_job_posting(html):
        draft.url = url
        return draft
    content = page_text(html)
    if len(content) < MIN_TEXT:
        raise TextNeededError(
            "Cette page ne donne pas le texte de l'offre : colle-le, les informations seront "
            "remplies à partir de lui."
        )
    return _from_text(llm, content, url)


def add_offer(
    session: Session,
    profile: CandidateProfile,
    candidate_id: uuid.UUID,
    draft: OfferDraft,
    *,
    applied_on: date | None = None,
) -> JobMatch:
    """Enregistre l'offre, la note, et la classe en candidature si `applied_on` est donné.

    Ajouter de nouveau une offre (même lien) corrige la précédente."""
    today = today_in_paris()
    url = clean_url(draft.url) if draft.url else None
    previous = proposals(session, candidate_id)

    job = _find_by_url(session, url) if url else _find_by_text(session, draft.description)
    match = next((m for m in previous if job and m.job_id == job.id), None)
    if match is not None and match.status == "applied":
        raise DuplicateOfferError("Cette offre est déjà dans tes candidatures.")
    if match is not None and not is_manual(match.job.source):
        if applied_on is None:
            raise DuplicateOfferError("Cette offre est déjà dans ton onglet « Offres du jour ».")
        return _apply(session, match, applied_on)
    if match is not None:
        previous.remove(match)
        session.delete(match)
        session.flush()
    if job is None or is_manual(job.source):
        job = _save_job(session, draft, url, job)

    verdict = score_job(Candidate.from_profile(profile, today), job, strict=False)
    if any(same_offer_key(m.job) == same_offer_key(job) for m in previous):
        verdict.warnings.append("Ressemble à une offre que tu as déjà vue (même poste)")
    match = to_match(candidate_id, job, verdict, MANUAL_RANK, today)
    match.job = job
    session.add(match)
    session.flush()
    if applied_on is not None:
        return _apply(session, match, applied_on)
    session.commit()
    return match


def _apply(session: Session, match: JobMatch, applied_on: date) -> JobMatch:
    record_application(session, match, applied_on)
    match.status = "applied"
    match.decided_at = datetime.now(UTC)
    session.commit()
    return match


def _save_job(session: Session, draft: OfferDraft, url: str | None, job: Job | None) -> Job:
    source = manual_source(url)
    source_job_id = _text_id(url or draft.description)
    postal_code = _POSTAL_CODE.search(draft.location or "")
    published_at = (
        datetime.combine(draft.published_on, time(12), UTC) if draft.published_on else None
    )
    fields = normalize_job(
        RawJob(
            source=source,
            source_job_id=source_job_id,
            title=draft.title,
            description=draft.description,
            company=draft.company,
            location=draft.location,
            postal_code=postal_code.group(0) if postal_code else None,
            contract=draft.contract,
            salary=draft.salary,
            url=url,
            published_at=published_at,
        )
    )
    if draft.contract == "VIE":
        fields["contract_type"] = "VIE"
    fields |= {"category": categorize(draft.title), "quality_status": "valid"}
    if job is None:
        job = Job(source=source, source_job_id=source_job_id)
        session.add(job)
    for name, value in fields.items():
        setattr(job, name, value)
    session.flush()
    return job
