"""Construction et mise à jour du profil, stockage en base (table candidates)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Candidate
from app.profile.cv_reader import CvFile
from app.profile.llm import ProfileLlm, ProfileUpdate
from app.profile.relevance import refresh_relevance
from app.profile.schema import CandidateProfile, Certification, CvData, Skill
from app.profile.skills import load_catalog, skill_key


def _skill_keys(skills: list[Skill]) -> set[str]:
    catalog = load_catalog()
    return {skill_key(catalog.canonical(skill.name)) for skill in skills}


def add_skills(existing: list[Skill], new: list[Skill]) -> list[Skill]:
    """Ajoute les compétences absentes (via le référentiel : « Postgres » = PostgreSQL)."""
    catalog = load_catalog()
    keys = _skill_keys(existing)
    result = list(existing)
    for skill in new:
        name = catalog.canonical(skill.name)
        key = skill_key(name)
        if not key or key in keys:
            continue
        ref = catalog.get(name)
        skill = skill.model_copy(update={"name": name})
        if skill.category is None and ref is not None:
            skill.category = ref.category
        result.append(skill)
        keys.add(key)
    return result


def _add_certifications(existing: list[Certification], new: list[Certification]):
    names = {skill_key(c.name) for c in existing}
    return existing + [c for c in new if c.name and skill_key(c.name) not in names]


def _merge_fields(current: Any, update: Any) -> Any:
    """Copie les champs renseignés de `update` (None et listes vides = inchangés)."""
    changes = {
        key: value
        for key, value in update.model_dump(exclude_unset=False).items()
        if value not in (None, [], "")
    }
    return current.model_copy(update=changes)


def profile_from_cv(data: CvData, previous: CandidateProfile | None) -> CandidateProfile:
    """Profil issu d'un nouveau CV. Ce que l'utilisateur a saisi lui-même est conservé."""
    profile = CandidateProfile(**data.model_dump())
    profile.hard_skills = add_skills([], profile.hard_skills)
    if previous is not None:
        profile.job_search = previous.job_search
        profile.rejected_suggestions = previous.rejected_suggestions
        kept_skills = [s for s in previous.hard_skills if s.source != "cv"]
        profile.hard_skills = add_skills(profile.hard_skills, kept_skills)
        kept_soft = [s for s in previous.soft_skills if s.source != "cv"]
        profile.soft_skills = add_skills(profile.soft_skills, kept_soft)
        kept_certs = [c for c in previous.certifications if c.source != "cv"]
        profile.certifications = _add_certifications(profile.certifications, kept_certs)
        profile.confirmed_empty = [
            section for section in previous.confirmed_empty if not getattr(profile, section)
        ]
    return refresh_relevance(profile)


def apply_update(profile: CandidateProfile, update: ProfileUpdate) -> CandidateProfile:
    """Applique un message libre interprété par le LLM (ajouts uniquement)."""
    profile = profile.model_copy(deep=True)
    if update.set_identity:
        profile.identity = _merge_fields(profile.identity, update.set_identity)
    if update.set_headline:
        profile.headline = _merge_fields(profile.headline, update.set_headline)
    if update.set_job_search:
        profile.job_search = _merge_fields(profile.job_search, update.set_job_search)
    for section in ("education", "experiences", "projects", "languages"):
        added = getattr(update, f"add_{section}")
        if added:
            setattr(profile, section, getattr(profile, section) + added)
    user = {"source": "utilisateur"}
    profile.certifications = _add_certifications(
        profile.certifications, [c.model_copy(update=user) for c in update.add_certifications]
    )
    profile.hard_skills = add_skills(
        profile.hard_skills, [s.model_copy(update=user) for s in update.add_hard_skills]
    )
    profile.soft_skills = add_skills(
        profile.soft_skills, [s.model_copy(update=user) for s in update.add_soft_skills]
    )
    # Une section complétée n'est plus « vide ».
    profile.confirmed_empty = [s for s in profile.confirmed_empty if not getattr(profile, s)]
    return refresh_relevance(profile)


# --- Stockage --------------------------------------------------------------------------


class ProfileStore:
    """Un seul profil (usage personnel) : la première ligne de la table candidates."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def candidate(self) -> Candidate | None:
        return self.session.scalars(select(Candidate).order_by(Candidate.created_at)).first()

    def load(self) -> CandidateProfile | None:
        candidate = self.candidate()
        if candidate is None or not candidate.profile:
            return None
        return CandidateProfile.model_validate(candidate.profile)

    def save(self, profile: CandidateProfile, cv: CvFile | None = None) -> Candidate:
        candidate = self.candidate()
        if candidate is None:
            candidate = Candidate()
            self.session.add(candidate)
        candidate.profile = profile.model_dump(mode="json")
        # Colonnes de synthèse, utiles au matching (Étape 5).
        identity = profile.identity
        full_name = " ".join(filter(None, [identity.first_name, identity.last_name]))
        candidate.full_name = full_name or None
        candidate.location = identity.city
        candidate.current_title = profile.headline.current_title
        years = profile.headline.years_of_experience
        candidate.years_of_experience = int(years) if years is not None else None
        candidate.desired_roles = profile.job_search.target_roles
        candidate.preferred_contract = profile.job_search.contract_types
        candidate.remote_preference = profile.job_search.remote_preference
        candidate.languages = [lang.model_dump() for lang in profile.languages]
        candidate.education = [edu.model_dump() for edu in profile.education]
        if cv is not None:
            candidate.raw_cv_text = cv.text
            candidate.cv_filename = cv.filename
            candidate.cv_sha256 = cv.sha256
            candidate.cv_uploaded_at = datetime.now(UTC)
        self.session.commit()
        return candidate

    def import_cv(
        self, cv: CvFile, llm: ProfileLlm, *, force: bool = False
    ) -> tuple[CandidateProfile, bool]:
        """(profil, CV analysé ?). Le même fichier n'est pas réanalysé, sauf si force."""
        candidate = self.candidate()
        previous = self.load()
        if previous is not None and candidate and candidate.cv_sha256 == cv.sha256 and not force:
            return previous, False
        profile = profile_from_cv(llm.extract(cv), previous)
        self.save(profile, cv)
        return profile, True
