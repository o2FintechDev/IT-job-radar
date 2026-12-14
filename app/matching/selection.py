"""Les offres du jour : au plus 5, jamais deux fois la même, au-dessus d'une note minimum."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, contains_eager

from app.config import get_settings
from app.db.models import Job, JobMatch
from app.ingestion.offer_page import MANUAL_PREFIX, is_manual
from app.matching.requirements import role_text
from app.matching.scorer import Candidate, Verdict, score_job
from app.processing.clean_jobs import normalize_company
from app.profile.schema import CandidateProfile

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
CLOSED_STATUS = {400, 404, 410}
# Les sites carrière redirigent souvent une offre fermée vers une page générale.
CLOSED_REDIRECTS = ("error=true", "offre-depubliee", "/accueil.aspx")


def today_in_paris() -> date:
    return datetime.now(PARIS).date()


def link_is_closed(url: str | None) -> bool:
    """Vrai si le lien répond que l'offre n'existe plus. En cas de doute : faux."""
    if not url:
        return False
    settings = get_settings()
    try:
        response = httpx.get(
            url,
            follow_redirects=True,
            timeout=15,
            headers={"User-Agent": settings.http_user_agent},
        )
    except httpx.HTTPError as exc:
        logger.warning("Lien non vérifié (%s) : %s", type(exc).__name__, url)
        return False
    return response.status_code in CLOSED_STATUS or any(
        marker in str(response.url) for marker in CLOSED_REDIRECTS
    )


def rank_jobs(
    session: Session, profile: CandidateProfile, candidate_id: uuid.UUID, today: date
) -> list[tuple[Job, Verdict]]:
    """Offres ouvertes, jamais proposées et compatibles, de la meilleure à la moins bonne."""
    since = datetime.now(UTC) - timedelta(days=get_settings().sync_published_since_days)
    stmt = select(Job).where(
        Job.source != "sample",
        Job.source.not_like(f"{MANUAL_PREFIX}%"),
        Job.duplicate_of_id.is_(None),
        Job.closed_at.is_(None),
        Job.quality_status != "invalid",
        or_(Job.published_at.is_(None), Job.published_at >= since),
        Job.id.not_in(select(JobMatch.job_id).where(JobMatch.candidate_id == candidate_id)),
    )
    candidate = Candidate.from_profile(profile, today)
    scored = [(job, score_job(candidate, job)) for job in session.scalars(stmt)]
    ranked = [(job, verdict) for job, verdict in scored if verdict.excluded is None]

    def order(item: tuple[Job, Verdict]) -> tuple[float, float]:
        job, verdict = item
        # À note égale, la plus récente d'abord : y répondre tôt compte.
        return -verdict.score, -(job.published_at.timestamp() if job.published_at else 0)

    return sorted(ranked, key=order)


def same_offer_key(job: Job) -> tuple[str, str, str]:
    return role_text(job.title), normalize_company(job.company), job.region or ""


def proposals(session: Session, candidate_id: uuid.UUID) -> list[JobMatch]:
    """Toutes les offres déjà proposées, les plus récentes d'abord."""
    stmt = (
        select(JobMatch)
        .join(JobMatch.job)
        .options(contains_eager(JobMatch.job))
        .where(JobMatch.candidate_id == candidate_id, JobMatch.proposed_on.is_not(None))
        .order_by(JobMatch.proposed_on.desc(), JobMatch.rank)
    )
    return list(session.scalars(stmt))


def chosen_on(match: JobMatch, day: date) -> bool:
    """Offre choisie ce jour-là par l'application. Ne comptent pas : les ajouts manuels et
    les offres au lien erroné, qui sont remplacées."""
    return match.proposed_on == day and match.status != "error" and not is_manual(match.job.source)


def _eligible(
    ranked: list[tuple[Job, Verdict]], previous: list[JobMatch], today: date
) -> Iterator[tuple[Job, Verdict, Callable[[], None]]]:
    """Filtre les offres trop faibles, répétées ou trop nombreuses pour une entreprise."""
    settings = get_settings()
    seen = {same_offer_key(match.job) for match in previous}
    per_company = Counter(
        normalize_company(match.job.company) for match in previous if chosen_on(match, today)
    )
    for job, verdict in ranked:
        if verdict.score < settings.daily_min_score:
            return
        key, company = same_offer_key(job), normalize_company(job.company)
        # Sans entreprise (annonces du secteur public), pas de limite par employeur.
        if key in seen or (company and per_company[company] >= settings.daily_max_per_company):
            continue

        def keep(key: tuple[str, str, str] = key, company: str = company) -> None:
            seen.add(key)
            per_company[company] += 1

        yield job, verdict, keep


def select_daily(
    session: Session,
    profile: CandidateProfile,
    candidate_id: uuid.UUID,
    *,
    today: date | None = None,
    is_closed: Callable[[str | None], bool] = link_is_closed,
) -> list[JobMatch]:
    """Complète la sélection du jour jusqu'à 5 offres et la renvoie.

    Relancer dans la journée ne remplace rien : une offre refusée compte dans les 5.
    """
    today = today or today_in_paris()
    previous = proposals(session, candidate_id)
    chosen = sum(chosen_on(match, today) for match in previous)
    rank = max((m.rank or 0 for m in previous if chosen_on(m, today)), default=0)
    size = get_settings().daily_offers
    if chosen < size:
        ranked = rank_jobs(session, profile, candidate_id, today)
        for job, verdict, keep in _eligible(ranked, previous, today):
            if is_closed(job.url):
                job.closed_at = datetime.now(UTC)
                continue
            keep()
            chosen += 1
            rank += 1
            session.add(to_match(candidate_id, job, verdict, rank, today))
            if chosen >= size:
                break
        session.commit()
    return [m for m in proposals(session, candidate_id) if chosen_on(m, today)]


def to_match(
    candidate_id: uuid.UUID, job: Job, verdict: Verdict, rank: int, today: date
) -> JobMatch:
    return JobMatch(
        candidate_id=candidate_id,
        job_id=job.id,
        score=verdict.score,
        skill_score=verdict.skill_score,
        role_score=verdict.role_score,
        experience_score=verdict.experience_score,
        location_score=verdict.location_score,
        contract_score=verdict.contract_score,
        matched_skills=verdict.matched_skills,
        missing_skills=verdict.missing_skills,
        warnings=verdict.warnings,
        contract=verdict.contract,
        experience_required=verdict.experience_required,
        rank=rank,
        proposed_on=today,
    )
