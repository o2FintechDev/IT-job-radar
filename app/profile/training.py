"""Lacunes du profil face aux offres collectées, et ressources pour les combler.

On compte, dans les offres IT de la base correspondant aux postes visés, la part qui
cite chaque compétence du référentiel. Une compétence souvent demandée et absente du
profil est une lacune ; on propose alors des formations ou certifications.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import Job
from app.processing.categorize import categorize
from app.processing.clean_jobs import strip_html
from app.profile.schema import CandidateProfile
from app.profile.skills import load_catalog, skill_key

TRAINING_FILE = Path(__file__).resolve().parents[2] / "data" / "training.yaml"
MIN_DEMAND = 0.05  # compétence citée dans au moins 5 % des offres
MAX_JOBS = 3000
RECENT_DAYS = 60


@lru_cache
def load_training(path: Path = TRAINING_FILE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


@dataclass
class MarketDemand:
    categories: list[str]
    jobs_analyzed: int
    counts: Counter[str]

    def share(self, skill: str) -> float:
        return self.counts[skill] / self.jobs_analyzed if self.jobs_analyzed else 0.0


def target_categories(profile: CandidateProfile) -> list[str]:
    titles = [*profile.job_search.target_roles, profile.headline.current_title or ""]
    found: dict[str, None] = {}
    for title in titles:
        for category in categorize(title):
            found.setdefault(category, None)
    return list(found)


def market_demand(session: Session, categories: list[str]) -> MarketDemand:
    """Compétences citées dans les offres récentes des familles de métiers visées."""
    since = datetime.now(UTC) - timedelta(days=RECENT_DAYS)
    stmt = (
        select(Job.title, Job.description, Job.category)
        .where(Job.duplicate_of_id.is_(None), Job.quality_status != "invalid")
        .where(or_(Job.published_at.is_(None), Job.published_at >= since))
        .order_by(Job.published_at.desc().nulls_last())
        .limit(MAX_JOBS)
    )
    catalog = load_catalog()
    counts: Counter[str] = Counter()
    analyzed = 0
    for title, description, job_categories in session.execute(stmt):
        if categories and not set(categories) & set(job_categories or []):
            continue
        analyzed += 1
        counts.update(catalog.find_in_text(f"{title}\n{strip_html(description)}"))
    return MarketDemand(categories=categories, jobs_analyzed=analyzed, counts=counts)


def _resources(skill: str) -> list[dict[str, Any]]:
    training = load_training()
    return training.get("skills", {}).get(skill) or training.get("general", [])


def recommendations(session: Session, profile: CandidateProfile) -> dict[str, Any]:
    categories = target_categories(profile)
    demand = market_demand(session, categories)
    catalog = load_catalog()
    owned = {skill_key(catalog.canonical(skill.name)) for skill in profile.hard_skills}

    skill_gaps, strengths = [], []
    for skill, count in demand.counts.most_common():
        share = demand.share(skill)
        if share < MIN_DEMAND:
            break
        entry = {"skill": skill, "demand_pct": round(100 * share), "jobs": count}
        if skill_key(skill) in owned:
            strengths.append(entry)
        else:
            ref = catalog.get(skill)
            skill_gaps.append(
                {**entry, "category": ref.category if ref else None, "resources": _resources(skill)}
            )

    training = load_training()
    certifications: list[dict[str, Any]] = []
    if not any(cert.relevant for cert in profile.certifications):
        seen: set[str] = set()
        for category in categories:
            for cert in training.get("certifications", {}).get(category, []):
                if cert["title"] not in seen:
                    seen.add(cert["title"])
                    certifications.append({**cert, "category": category})

    advice: list[dict[str, Any]] = []
    english = next((lang for lang in profile.languages if "angl" in lang.language.lower()), None)
    if english is None or not english.level:
        advice.append(
            {
                "message": "Aucun niveau d'anglais indiqué : beaucoup d'offres IT le demandent. "
                "Un test gratuit te donne un niveau à afficher.",
                "resources": training.get("english", []),
            }
        )
    if not profile.projects and len(profile.experiences) < 2:
        advice.append(
            {
                "message": "Peu d'expérience à montrer : un ou deux projets publiés sur GitHub "
                "prouvent tes compétences aux recruteurs.",
                "resources": [],
            }
        )

    return {
        "target_categories": categories,
        "jobs_analyzed": demand.jobs_analyzed,
        "skill_gaps": skill_gaps[:10],
        "strengths": strengths[:10],
        "certifications": certifications,
        "advice": advice,
        "funding": training.get("general", []),
    }
