"""Indicateurs de suivi des candidatures, calculés à partir de la table applications."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from statistics import mean, median
from typing import Any

from app.db.models import Application
from app.ingestion.offer_page import source_label
from app.matching import scorer
from app.matching.selection import PARIS

STATUS_LABELS = {
    "waiting": "En attente",
    "replied": "Réponse reçue",
    "interview": "Entretien",
    "offer": "Proposition d'embauche",
    "refused": "Refus",
    "withdrawn": "Abandonnée",
}
MAX_WEEKS = 12
TOP = 8


def days_waiting(application: Application, today: date) -> int | None:
    """Jours sans réponse, None si l'employeur a répondu ou si la candidature est abandonnée."""
    if application.status != "waiting":
        return None
    return (today - application.applied_on).days


def response_delay(application: Application) -> int | None:
    if application.response_on is None:
        return None
    return (application.response_on - application.applied_on).days


def had_interview(application: Application) -> bool:
    return application.interview_on is not None or application.status == "interview"


def _average(values: Iterable[float]) -> float | None:
    numbers = list(values)
    return round(mean(numbers), 1) if numbers else None


def _percent(part: int, total: int) -> int | None:
    return round(100 * part / total) if total else None


def _by_week(applications: list[Application], today: date) -> list[dict[str, Any]]:
    """Candidatures par semaine (lundi), semaines vides comprises."""

    def monday(day: date) -> date:
        return day - timedelta(days=day.weekday())

    counts = Counter(monday(a.applied_on) for a in applications)
    current = monday(today)
    first = max(min(counts), current - timedelta(weeks=MAX_WEEKS - 1))
    weeks = (current - first).days // 7 + 1
    return [
        {"week": (start := first + timedelta(weeks=i)), "count": counts[start]}
        for i in range(weeks)
    ]


def _group(
    applications: list[Application], label: Callable[[Application], str | None]
) -> list[dict[str, Any]]:
    """Nombre de candidatures, de réponses et note moyenne par valeur, les plus fréquentes
    d'abord."""
    groups: dict[str, list[Application]] = {}
    for application in applications:
        groups.setdefault(label(application) or "Non précisé", []).append(application)
    rows = [
        {
            "label": name,
            "count": len(items),
            "responses": sum(a.response_on is not None for a in items),
            "average_score": _average(a.score for a in items),
        }
        for name, items in groups.items()
    ]
    return sorted(rows, key=lambda row: (-row["count"], row["label"]))[:TOP]


def _top_skills(applications: list[Application], name: str) -> list[dict[str, Any]]:
    counts = Counter(skill for a in applications for skill in getattr(a, name))
    return [{"label": skill, "count": count} for skill, count in counts.most_common(TOP)]


def analyze(applications: list[Application], today: date, *, follow_up_days: int) -> dict[str, Any]:
    total = len(applications)
    if not total:
        return {"total": 0}
    waits = [days for a in applications if (days := days_waiting(a, today)) is not None]
    delays = [days for a in applications if (days := response_delay(a)) is not None]
    interviews = sum(had_interview(a) for a in applications)
    monday = today - timedelta(days=today.weekday())
    parts = (
        ("Compétences", "skill_score", scorer.SKILL_POINTS),
        ("Métier", "role_score", scorer.ROLE_POINTS),
        ("Expérience", "experience_score", scorer.EXPERIENCE_POINTS),
        ("Lieu", "location_score", scorer.LOCATION_POINTS),
        ("Contrat", "contract_score", scorer.CONTRACT_POINTS),
    )
    statuses = Counter(a.status for a in applications)
    return {
        "total": total,
        "this_week": sum(a.applied_on >= monday for a in applications),
        "this_month": sum(a.applied_on >= today.replace(day=1) for a in applications),
        "waiting": len(waits),
        "average_wait_days": _average(waits),
        "to_follow_up": sum(days >= follow_up_days for days in waits),
        "follow_up_days": follow_up_days,
        "responses": len(delays),
        "response_rate": _percent(len(delays), total),
        "average_response_days": _average(delays),
        "median_response_days": median(delays) if delays else None,
        "fastest_response_days": min(delays, default=None),
        "slowest_response_days": max(delays, default=None),
        "interviews": interviews,
        "interview_rate": _percent(interviews, total),
        "offers": statuses["offer"],
        "refusals": statuses["refused"],
        "average_score": _average(a.score for a in applications),
        # Délai entre la publication de l'offre et la candidature.
        "average_days_after_publication": _average(
            max(0, (a.applied_on - a.published_at.astimezone(PARIS).date()).days)
            for a in applications
            if a.published_at
        ),
        "score_parts": [
            {
                "label": label,
                "average": (average := _average(getattr(a, name) for a in applications)),
                "maximum": maximum,
                "percent": round(100 * average / maximum),
            }
            for label, name, maximum in parts
        ],
        "by_week": _by_week(applications, today),
        "by_status": [
            {
                "label": label,
                "count": statuses[status],
                "average_score": _average(a.score for a in applications if a.status == status),
            }
            for status, label in STATUS_LABELS.items()
            if statuses[status]
        ],
        "by_source": _group(applications, lambda a: source_label(a.source)),
        "by_role": _group(applications, lambda a: scorer.role_label(a.title)),
        "by_company": _group(applications, lambda a: a.company or "Secteur public"),
        "by_region": _group(applications, lambda a: a.region),
        "by_contract": _group(applications, lambda a: a.contract),
        "matched_skills": _top_skills(applications, "matched_skills"),
        "missing_skills": _top_skills(applications, "missing_skills"),
    }
