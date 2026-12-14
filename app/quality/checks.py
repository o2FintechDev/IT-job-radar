"""Contrôles qualité des offres normalisées."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MIN_DESCRIPTION_LENGTH = 50

VALID = "valid"
INCOMPLETE = "incomplete"  # exploitable, mais des informations manquent
INVALID = "invalid"  # inexploitable (pas de titre ou de description)


@dataclass(frozen=True, slots=True)
class QualityIssue:
    issue_type: str
    message: str
    severity: str  # "error" | "warning"


def check_job(fields: dict[str, Any]) -> list[QualityIssue]:
    issues: list[QualityIssue] = []
    if not fields.get("title"):
        issues.append(QualityIssue("missing_title", "Titre absent", "error"))
    description = fields.get("description") or ""
    if not description:
        issues.append(QualityIssue("missing_description", "Description absente", "error"))
    elif len(description) < MIN_DESCRIPTION_LENGTH:
        issues.append(
            QualityIssue(
                "short_description",
                f"Description de moins de {MIN_DESCRIPTION_LENGTH} caractères",
                "warning",
            )
        )
    if not fields.get("company"):
        issues.append(QualityIssue("missing_company", "Entreprise non renseignée", "warning"))
    if not fields.get("region"):
        issues.append(QualityIssue("unknown_region", "Région non identifiée", "warning"))
    if not fields.get("contract_type"):
        issues.append(QualityIssue("unknown_contract", "Type de contrat non identifié", "warning"))
    if not fields.get("published_at"):
        issues.append(QualityIssue("missing_date", "Date de publication absente", "warning"))
    return issues


def quality_status(issues: list[QualityIssue]) -> str:
    if any(issue.severity == "error" for issue in issues):
        return INVALID
    return INCOMPLETE if issues else VALID
