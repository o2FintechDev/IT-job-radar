"""API des offres du jour : sélection, avancement et réponse de l'utilisateur."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.applications.service import record_application
from app.db.models import Job, JobMatch
from app.db.session import SessionLocal, get_db
from app.ingestion.offer_page import (
    MANUAL_PREFIX,
    OfferDraft,
    OfferPageError,
    TextNeededError,
    is_manual,
    source_label,
)
from app.jobs.daily_offers import DailyRunner, runner
from app.matching import scorer
from app.matching.manual import DuplicateOfferError, add_offer, prepare_draft
from app.matching.requirements import offer_region
from app.matching.selection import chosen_on, proposals, select_daily, today_in_paris
from app.profile.llm import ProfileLlm, get_profile_llm
from app.profile.service import ProfileStore

router = APIRouter(prefix="/offers", tags=["offers"])

Db = Annotated[Session, Depends(get_db)]
Llm = Annotated[ProfileLlm, Depends(get_profile_llm)]

OfferStatus = Literal["new", "interested", "rejected", "applied", "error"]


def get_runner() -> DailyRunner:
    return runner


Runner = Annotated[DailyRunner, Depends(get_runner)]


class ScorePart(BaseModel):
    label: str
    points: float
    maximum: int


class Offer(BaseModel):
    id: uuid.UUID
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
    score: float
    parts: list[ScorePart]
    matched_skills: list[str]
    missing_skills: list[str]
    warnings: list[str]
    proposed_on: date
    status: OfferStatus
    rejection_reason: str | None
    # Offre ajoutée par l'utilisateur, et site où elle a été vue.
    manual: bool
    source_label: str


class DraftRequest(BaseModel):
    url: str | None = Field(None, max_length=2000)
    text: str | None = Field(None, max_length=100_000)


class Draft(BaseModel):
    """Informations à vérifier par l'utilisateur avant l'enregistrement."""

    url: str | None = Field(None, max_length=2000)
    title: str = Field("", max_length=300)
    company: str | None = Field(None, max_length=300)
    location: str | None = Field(None, max_length=500)
    contract: str | None = Field(None, max_length=50)
    salary: str | None = Field(None, max_length=300)
    published_on: date | None = None
    description: str = Field("", max_length=100_000)


class DraftResponse(BaseModel):
    offer: Draft
    # Le site ne peut pas être lu : l'utilisateur doit coller le texte.
    needs_text: bool = False
    message: str | None = None


class NewOffer(Draft):
    # Renseigné si la candidature est déjà envoyée.
    applied_on: date | None = None


class RunInfo(BaseModel):
    running: bool
    step: str
    new_jobs: int | None
    failed_sources: list[str]
    error: str | None


class DailyOffers(BaseModel):
    today: date
    offers: list[Offer]
    history: list[Offer]
    # Offres ajoutées par l'utilisateur, hors refus.
    added: list[Offer]
    # Offres du jour parties dans les candidatures.
    applied_today: int
    last_collected_at: datetime | None
    run: RunInfo


class Decision(BaseModel):
    status: OfferStatus
    reason: str | None = Field(None, max_length=500)


def _offer(match: JobMatch) -> Offer:
    job = match.job
    parts = (
        ("Compétences", match.skill_score, scorer.SKILL_POINTS),
        ("Métier", match.role_score, scorer.ROLE_POINTS),
        ("Expérience", match.experience_score, scorer.EXPERIENCE_POINTS),
        ("Lieu", match.location_score, scorer.LOCATION_POINTS),
        ("Contrat", match.contract_score, scorer.CONTRACT_POINTS),
    )
    return Offer(
        id=match.id,
        title=job.title,
        company=job.company,
        location=job.location,
        region=job.region or offer_region(job.title, job.location),
        remote=job.remote,
        contract=match.contract,
        salary=job.salary,
        experience_required=match.experience_required,
        published_at=job.published_at,
        url=job.url,
        score=match.score,
        parts=[ScorePart(label=name, points=pts, maximum=top) for name, pts, top in parts],
        matched_skills=match.matched_skills,
        missing_skills=match.missing_skills,
        warnings=match.warnings,
        proposed_on=match.proposed_on,
        status=match.status,
        rejection_reason=match.rejection_reason,
        manual=is_manual(job.source),
        source_label=source_label(job.source),
    )


@router.get("", response_model=DailyOffers)
def get_offers(db: Db, daily: Runner) -> dict[str, Any]:
    """Offres du jour, offres des jours précédents et avancement de la sélection."""
    candidate = ProfileStore(db).candidate()
    today = today_in_paris()
    proposed = proposals(db, candidate.id) if candidate else []
    # Une offre à laquelle on a postulé n'est plus proposée : voir GET /applications.
    matches = [m for m in proposed if m.status != "applied"]
    added = [m for m in matches if is_manual(m.job.source) and m.status in ("new", "interested")]
    chosen_today = [m for m in proposed if chosen_on(m, today)]
    offers = [m for m in chosen_today if m.status != "applied"]
    return {
        "today": today,
        "offers": [_offer(m) for m in offers],
        "added": [_offer(m) for m in added],
        "history": [_offer(m) for m in matches if m not in offers and m not in added],
        "applied_today": len(chosen_today) - len(offers),
        "last_collected_at": db.scalar(
            select(func.max(Job.created_at)).where(
                Job.source != "sample", Job.source.not_like(f"{MANUAL_PREFIX}%")
            )
        ),
        "run": RunInfo(**vars(daily.status)),
    }


@router.post("/run", response_model=RunInfo, status_code=202)
def run_selection(db: Db, daily: Runner) -> RunInfo:
    """Collecte les nouvelles offres et complète la sélection du jour, en arrière-plan."""
    if ProfileStore(db).load() is None:
        raise HTTPException(status_code=404, detail="Aucun profil : importe d'abord ton CV.")
    if not daily.start(SessionLocal):
        raise HTTPException(status_code=409, detail="Une sélection est déjà en cours.")
    return RunInfo(**vars(daily.status))


@router.post("/draft", response_model=DraftResponse)
def read_draft(db: Db, llm: Llm, request: DraftRequest) -> DraftResponse:
    """Remplit les informations d'une offre à partir de son lien ou de son texte."""
    try:
        draft = prepare_draft(db, llm, request.url, request.text)
    except TextNeededError as exc:
        return DraftResponse(offer=Draft(url=request.url), needs_text=True, message=str(exc))
    except OfferPageError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return DraftResponse(
        # Un intitulé démesuré (page mal lue) ne doit pas provoquer d'erreur.
        offer=Draft(**{**vars(draft), "title": draft.title[:300]}),
        message=None if draft.title else "Intitulé non trouvé : complète-le à la main.",
    )


@router.post("", response_model=Offer, status_code=201)
def create_offer(db: Db, new: NewOffer) -> Offer:
    """Enregistre et note une offre vue ailleurs, candidature déjà envoyée ou non."""
    store = ProfileStore(db)
    profile, candidate = store.load(), store.candidate()
    if profile is None or candidate is None:
        raise HTTPException(status_code=404, detail="Aucun profil : importe d'abord ton CV.")
    if not new.title.strip() or not new.description.strip():
        raise HTTPException(status_code=422, detail="L'intitulé et le texte sont nécessaires.")
    if new.applied_on and new.applied_on > today_in_paris():
        raise HTTPException(
            status_code=422, detail="La date de candidature ne peut pas être dans le futur."
        )
    draft = OfferDraft(**new.model_dump(exclude={"applied_on"}))
    try:
        match = add_offer(db, profile, candidate.id, draft, applied_on=new.applied_on)
    except DuplicateOfferError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OfferPageError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _offer(match)


@router.put("/{match_id}", response_model=Offer)
def decide(db: Db, daily: Runner, match_id: uuid.UUID, decision: Decision) -> Offer:
    """Intéressée, pas pour moi (avec une raison), candidature envoyée (enregistrée à part) ou
    lien erroné (l'offre est fermée et remplacée)."""
    match = db.get(JobMatch, match_id)
    if match is None or match.proposed_on is None:
        raise HTTPException(status_code=404, detail="Offre introuvable")
    if match.status == "applied" and decision.status != "applied":
        raise HTTPException(
            status_code=409, detail="Retire d'abord cette offre de tes candidatures."
        )
    if decision.status == "applied":
        record_application(db, match)
    if decision.status == "error":
        match.job.closed_at = datetime.now(UTC)
    elif match.status == "error":
        match.job.closed_at = None  # signalement annulé
    match.status = decision.status
    match.rejection_reason = decision.reason if decision.status == "rejected" else None
    match.decided_at = None if decision.status == "new" else datetime.now(UTC)
    db.commit()
    profile = ProfileStore(db).load()
    replaceable = match.proposed_on == today_in_paris() and not is_manual(match.job.source)
    if decision.status == "error" and replaceable and profile and not daily.status.running:
        select_daily(db, profile, match.candidate_id)
    return _offer(match)
