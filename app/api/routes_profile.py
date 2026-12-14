"""API du profil maître : import du CV, formulaire, chatbot et formations."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.profile import assistant
from app.profile.cv_reader import MAX_CV_BYTES, CvReadError, read_cv
from app.profile.llm import LlmError, LlmNotConfiguredError, ProfileLlm, get_profile_llm
from app.profile.relevance import refresh_relevance
from app.profile.schema import CandidateProfile
from app.profile.service import ProfileStore, apply_update
from app.profile.training import recommendations

router = APIRouter(prefix="/profile", tags=["profile"])

Db = Annotated[Session, Depends(get_db)]
Llm = Annotated[ProfileLlm, Depends(get_profile_llm)]


class CvInfo(BaseModel):
    filename: str | None
    uploaded_at: str | None


class ProfileResponse(BaseModel):
    profile: CandidateProfile
    cv: CvInfo | None
    completeness: dict[str, Any]
    next_question: assistant.Question | None
    rescanned: bool | None = None
    # Fournisseur qui a analysé le CV (utile quand LLM_PROVIDER est une liste).
    analyzed_by: str | None = None


class ChatMessage(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ChatResponse(ProfileResponse):
    reply: str


def _response(store: ProfileStore, profile: CandidateProfile, **extra: Any) -> dict[str, Any]:
    candidate = store.candidate()
    cv = None
    if candidate is not None and candidate.cv_filename:
        uploaded = candidate.cv_uploaded_at.isoformat() if candidate.cv_uploaded_at else None
        cv = CvInfo(filename=candidate.cv_filename, uploaded_at=uploaded)
    return {
        "profile": profile,
        "cv": cv,
        "completeness": assistant.completeness(profile),
        "next_question": assistant.next_question(profile),
        **extra,
    }


def _load(store: ProfileStore) -> CandidateProfile:
    profile = store.load()
    if profile is None:
        raise HTTPException(status_code=404, detail="Aucun profil : importe d'abord ton CV.")
    return profile


@router.get("", response_model=ProfileResponse)
def get_profile(db: Db) -> dict[str, Any]:
    store = ProfileStore(db)
    return _response(store, _load(store))


@router.post("/cv", response_model=ProfileResponse)
def upload_cv(
    db: Db,
    llm: Llm,
    file: Annotated[UploadFile, File(description="CV en PDF, Word (.docx) ou texte")],
    force: Annotated[
        bool, Query(description="Réanalyser même si le fichier est identique")
    ] = False,
) -> dict[str, Any]:
    content = file.file.read(MAX_CV_BYTES + 1)
    try:
        cv = read_cv(file.filename or "", content)
    except CvReadError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    store = ProfileStore(db)
    try:
        profile, rescanned = store.import_cv(cv, llm, force=force)
    except LlmError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _response(store, profile, rescanned=rescanned, analyzed_by=getattr(llm, "used", None))


@router.put("", response_model=ProfileResponse)
def save_profile(db: Db, profile: CandidateProfile) -> dict[str, Any]:
    """Enregistre le profil modifié dans le formulaire."""
    store = ProfileStore(db)
    profile.confirmed_empty = [s for s in profile.confirmed_empty if not getattr(profile, s)]
    profile = refresh_relevance(profile)
    store.save(profile)
    return _response(store, profile)


@router.post("/assistant/answer", response_model=ProfileResponse)
def answer_question(db: Db, answer: assistant.Answer) -> dict[str, Any]:
    store = ProfileStore(db)
    try:
        profile = assistant.apply_answer(_load(store), answer)
    except assistant.AnswerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    store.save(profile)
    return _response(store, profile)


@router.post("/assistant/restart", response_model=ProfileResponse)
def restart_questions(db: Db) -> dict[str, Any]:
    """Repose les questions passées."""
    store = ProfileStore(db)
    profile = assistant.restart(_load(store))
    store.save(profile)
    return _response(store, profile)


@router.post("/assistant/message", response_model=ChatResponse)
def chat(db: Db, llm: Llm, message: ChatMessage) -> dict[str, Any]:
    """Message libre : Claude répond et ajoute au profil ce que l'utilisateur affirme."""
    store = ProfileStore(db)
    profile = _load(store)
    try:
        update = llm.interpret(profile, message.message)
    except LlmNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LlmError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    profile = apply_update(profile, update)
    store.save(profile)
    return _response(store, profile, reply=update.reply)


@router.get("/training")
def training(db: Db) -> dict[str, Any]:
    """Compétences demandées par les offres et absentes du profil, avec des formations."""
    store = ProfileStore(db)
    return recommendations(db, _load(store))
