"""Note sur 100 d'une offre pour un profil, sans LLM et entièrement explicable.

Compétences 40, métier 25, expérience 15, lieu 15, contrat 5. Une offre clairement
incompatible est écartée (Verdict.excluded) ; une information absente de l'annonce donne
une note moyenne et un point à vérifier, jamais une élimination.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from app.db.models import Job
from app.matching.requirements import (
    asks_confirmed,
    offer_contract,
    offer_region,
    required_experience,
    role_text,
)
from app.processing.categorize import categorize
from app.processing.clean_jobs import (
    normalize_company,
    normalize_region,
    normalize_text,
    region_from_city,
    strip_html,
)
from app.profile.schema import CandidateProfile, Experience
from app.profile.skills import load_catalog

ROLES_FILE = Path(__file__).resolve().parents[2] / "data" / "roles.yaml"

SKILL_POINTS = 40
ROLE_POINTS = 25
EXPERIENCE_POINTS = 15
LOCATION_POINTS = 15
CONTRACT_POINTS = 5

# Au-delà de cet écart (en années), l'offre est écartée.
MAX_EXPERIENCE_GAP = 2.5
LEVEL_WEIGHTS = {"notions": 0.5, "intermediaire": 0.9, "avance": 1.0, "expert": 1.0}
DEFAULT_LEVEL_WEIGHT = 0.8
# Une annonce qui ne cite qu'une compétence ne doit pas obtenir 100 % : on ajoute à la
# moyenne deux compétences fictives de valeur moyenne.
PRIOR_SKILLS = 2
PRIOR_VALUE = 0.45
OVERSEAS = {"Guadeloupe", "Martinique", "Guyane", "La Réunion", "Mayotte"}
_NATIONAL = re.compile(r"\b(?:france|national|nationale|toute la france|partout)\b")


# --- Métiers -------------------------------------------------------------------


@dataclass(frozen=True)
class RoleRef:
    names: tuple[str, ...]
    related: tuple[str, ...]
    exclude: frozenset[str] = frozenset()
    label: str = ""


@lru_cache
def load_roles(path: Path = ROLES_FILE) -> dict[str, RoleRef]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {
        role_text(item["name"]): RoleRef(
            names=tuple(role_text(n) for n in (item["name"], *(item.get("aliases") or ()))),
            related=tuple(role_text(n) for n in item.get("related") or ()),
            exclude=frozenset(item.get("exclude") or ()),
            label=item["name"],
        )
        for item in data.get("roles", [])
    }


def find_role(target: str) -> RoleRef:
    """Métier du référentiel, ou l'intitulé tel quel s'il n'y figure pas."""
    key = role_text(target)
    found = next((role for role in load_roles().values() if key in role.names), None)
    return found or RoleRef(names=(key,), related=())


def role_label(title: str) -> str:
    """Métier du référentiel correspondant à un intitulé d'offre, sinon « Autre »."""
    text = role_text(title)
    roles = load_roles().values()
    best = max(roles, key=lambda role: _title_fit(text, [role]))
    return best.label if _title_fit(text, [best]) else "Autre"


def _title_fit(title: str, roles: list[RoleRef]) -> float:
    """1 si l'intitulé figure tel quel, 0,85 si tous ses mots sont présents, 0 sinon."""
    padded, words = f" {title} ", set(title.split())
    best = 0.0
    for role in roles:
        if words & role.exclude:
            continue
        for name in role.names:
            if f" {name} " in padded:
                return 1.0
            parts = name.split()
            if len(parts) > 1 and words.issuperset(parts):
                best = 0.85
    return best


# --- Candidat ------------------------------------------------------------------


def _months(value: str | None) -> int | None:
    match = re.match(r"(\d{4})(?:-(\d{1,2}))?", value or "")
    return int(match.group(1)) * 12 + int(match.group(2) or 1) - 1 if match else None


def experience_years(profile: CandidateProfile, today: date) -> float:
    """Années d'expérience, stages compris (une période commune à deux postes compte une fois)."""

    def period(item: Experience) -> range:
        start = _months(item.start_date)
        end = today.year * 12 + today.month - 1 if item.current else _months(item.end_date)
        return range(start, end) if start is not None and end is not None else range(0)

    months = {month for item in profile.experiences for month in period(item)}
    return max(profile.headline.years_of_experience or 0.0, len(months) / 12)


def _regions(locations: list[str]) -> set[str]:
    found = (normalize_region(place) or region_from_city(place) for place in locations)
    return {region for region in found if region}


@dataclass
class Candidate:
    """Le profil, préparé une fois pour noter toutes les offres."""

    skills: dict[str, float]
    roles: list[RoleRef]
    related_roles: list[RoleRef]
    categories: set[str]
    years: float
    regions: set[str]
    places: set[str]
    national: bool
    remote_preference: str
    contracts: set[str]
    excluded_companies: set[str]

    @classmethod
    def from_profile(cls, profile: CandidateProfile, today: date) -> Candidate:
        search = profile.job_search
        targets = search.target_roles or [
            t for t in [profile.headline.current_title] if t and t.strip()
        ]
        roles = list(dict.fromkeys(find_role(target) for target in targets))
        related = dict.fromkeys(find_role(name) for role in roles for name in role.related)
        return cls(
            skills=_owned_skills(profile),
            roles=roles,
            related_roles=[role for role in related if role not in roles],
            categories={category for target in targets for category in categorize(target)},
            years=experience_years(profile, today),
            regions=_regions(search.locations),
            places={normalize_text(p) for p in search.locations if normalize_text(p)},
            national=bool(
                _NATIONAL.search(normalize_text(search.mobility))
                or any(_NATIONAL.fullmatch(normalize_text(p)) for p in search.locations)
            ),
            remote_preference=normalize_text(search.remote_preference),
            contracts=set(search.contract_types),
            excluded_companies={
                name for c in search.companies_excluded if (name := normalize_company(c))
            },
        )


def _owned_skills(profile: CandidateProfile) -> dict[str, float]:
    """Compétences du référentiel -> poids selon le niveau (meilleur niveau déclaré)."""
    catalog = load_catalog()
    owned: dict[str, float] = {}

    def add(label: str, weight: float) -> None:
        ref = catalog.get(label)
        # « Flux ETL et pipelines » contient la compétence ETL, « AWS (Athena) » AWS.
        for name in [ref.name] if ref else catalog.find_in_text(label):
            owned[name] = max(owned.get(name, 0.0), weight)

    for skill in profile.hard_skills:
        add(skill.name, LEVEL_WEIGHTS.get(normalize_text(skill.level), DEFAULT_LEVEL_WEIGHT))
    for item in [*profile.experiences, *profile.projects]:
        for technology in item.technologies:
            if not (ref := catalog.get(technology)) or ref.name not in owned:
                add(technology, DEFAULT_LEVEL_WEIGHT)
    return owned


# --- Note ------------------------------------------------------------------------


@dataclass
class Verdict:
    score: float = 0.0
    skill_score: float = 0.0
    role_score: float = 0.0
    experience_score: float = 0.0
    location_score: float = 0.0
    contract_score: float = 0.0
    matched_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    # Informations absentes de l'annonce ou exigences un peu au-dessus du profil.
    warnings: list[str] = field(default_factory=list)
    experience_required: int | None = None
    contract: str | None = None
    # Raison de l'élimination, None si l'offre reste candidate.
    excluded: str | None = None


def _role(candidate: Candidate, job: Job) -> float:
    title = role_text(job.title)
    if not candidate.roles:
        return 0.5  # aucun poste visé renseigné : les autres critères départagent
    if fit := _title_fit(title, candidate.roles):
        return fit
    if fit := _title_fit(title, candidate.related_roles):
        return 0.65 * fit
    if set(title.split()) & frozenset().union(*(role.exclude for role in candidate.roles)):
        return 0.0
    return 0.3 if candidate.categories & set(job.category or []) else 0.0


def _experience(
    candidate: Candidate, required: int | None, confirmed: bool, warnings: list[str]
) -> float:
    if required is None and confirmed and candidate.years < 2:
        warnings.append("Demande une expérience confirmée, sans préciser le nombre d'années")
        return 0.0
    if required is None:
        warnings.append("Expérience demandée non précisée")
        return 0.6
    gap = required - candidate.years
    if gap <= 0.5:
        return 1.0
    warnings.append(f"Demande {required} an{'s' if required > 1 else ''} d'expérience")
    return max(0.0, 1.0 - 0.5 * gap)


def _location(candidate: Candidate, job: Job, warnings: list[str]) -> float:
    """0 : lieu refusé."""
    wants_remote = "complet" in candidate.remote_preference
    region = job.region or offer_region(job.title, job.location)
    if job.remote == "full":
        return 1.0
    if not candidate.regions and not candidate.places:
        fit = 0.7
    elif region in candidate.regions or _in_places(candidate.places, job.location):
        fit = 1.0
    elif region is None:
        warnings.append("Région non reconnue : vérifie le lieu")
        fit = 0.5
    elif candidate.national:
        warnings.append(f"Hors de tes régions ({region})")
        fit = 0.1 if region in OVERSEAS else 0.4
    else:
        return 0.0
    return fit * 0.5 if wants_remote else fit


def _in_places(places: set[str], location: str | None) -> bool:
    padded = f" {normalize_text(location)} "
    return any(f" {place} " in padded for place in places)


def score_job(candidate: Candidate, job: Job, *, strict: bool = True) -> Verdict:
    """Note une offre. Avec strict=False (offre ajoutée par l'utilisateur), une offre
    incompatible est quand même notée : la raison devient un point à vérifier."""
    verdict = Verdict(
        contract=offer_contract(job.contract_type, job.title, job.description),
        experience_required=job.experience_required
        if job.experience_required is not None
        else required_experience(job.title, job.description),
    )

    if normalize_company(job.company) in candidate.excluded_companies:
        verdict.excluded = "entreprise exclue"
        if strict:
            return verdict
        verdict.warnings.append("Entreprise que tu as exclue")
    if candidate.contracts and verdict.contract and verdict.contract not in candidate.contracts:
        verdict.excluded = "contrat"
        if strict:
            return verdict
    if (verdict.experience_required or 0) - candidate.years > MAX_EXPERIENCE_GAP:
        verdict.excluded = "expérience"
        if strict:
            return verdict
    role = _role(candidate, job)
    if role == 0:
        verdict.excluded = "métier"
        if strict:
            return verdict
        verdict.warnings.append("Métier différent de tes postes visés")
    location = _location(candidate, job, verdict.warnings)
    if location == 0:
        verdict.excluded = "lieu"
        if strict:
            return verdict
        verdict.warnings.append("Hors de tes lieux acceptés")

    wanted = load_catalog().find_in_text(f"{job.title}\n{strip_html(job.description)}")
    verdict.matched_skills = [name for name in wanted if name in candidate.skills]
    verdict.missing_skills = [name for name in wanted if name not in candidate.skills]
    if not wanted:
        verdict.warnings.append("Aucune technologie précise citée dans l'annonce")
    owned = sum(candidate.skills[name] for name in verdict.matched_skills)
    skills = (owned + PRIOR_SKILLS * PRIOR_VALUE) / (len(wanted) + PRIOR_SKILLS)

    if verdict.contract is None:
        verdict.warnings.append("Contrat non précisé")

    verdict.skill_score = round(SKILL_POINTS * skills, 1)
    verdict.role_score = round(ROLE_POINTS * role, 1)
    verdict.experience_score = round(
        EXPERIENCE_POINTS
        * _experience(
            candidate,
            verdict.experience_required,
            asks_confirmed(job.description),
            verdict.warnings,
        ),
        1,
    )
    verdict.location_score = round(LOCATION_POINTS * location, 1)
    contract = 1.0 if verdict.contract else 0.6
    if candidate.contracts and verdict.contract and verdict.contract not in candidate.contracts:
        verdict.warnings.append(f"Contrat que tu n'acceptes pas ({verdict.contract})")
        contract = 0.0
    verdict.contract_score = round(CONTRACT_POINTS * contract, 1)
    verdict.score = round(
        verdict.skill_score
        + verdict.role_score
        + verdict.experience_score
        + verdict.location_score
        + verdict.contract_score,
        1,
    )
    return verdict
