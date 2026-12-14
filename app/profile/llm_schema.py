"""Schémas envoyés à Claude (sorties structurées) et conversion vers le profil.

L'API limite un schéma à 24 champs optionnels et 16 champs à types multiples
(`str | None`...). Ici, tous les champs sont donc obligatoires et d'un seul type :
une valeur inconnue est une chaîne vide ou une liste vide. La conversion vers le
profil (app.profile.schema) remet ensuite None à la place des chaînes vides.
"""

from __future__ import annotations

import re
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel, Field

from app.profile.schema import (
    CandidateProfile,
    CvData,
    Headline,
    Identity,
    JobSearch,
)

UNKNOWN = "Chaîne vide si l'information n'est pas écrite."


class LlmOffer(BaseModel):
    """Offre d'emploi lue dans un texte collé ou dans la page d'un site."""

    title: str = Field(description="Intitulé exact du poste, sans (H/F). Vide si aucune offre")
    company: str = Field(description="Employeur")
    location: str = Field(description="Ville, avec code postal ou département s'il est écrit")
    contract: str = Field(
        description="CDI, CDD, Stage, Alternance, Freelance, Intérim, Fonction publique ou VIE"
    )
    salary: str = Field(description="Salaire, recopié")
    published_on: str = Field(description="Date de publication AAAA-MM-JJ si elle est écrite")
    first_words: str = Field(
        description="Les 6 premiers mots de la description de l'offre (après les menus et les "
        "formulaires), recopiés à l'identique"
    )
    last_words: str = Field(
        description="Les 6 derniers mots de la description de l'offre (avant les boutons et les "
        "autres offres), recopiés à l'identique"
    )


class LlmIdentity(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str
    address: str = Field(description="Rue et numéro")
    city: str
    postal_code: str
    country: str
    linkedin_url: str
    github_url: str
    portfolio_url: str
    driving_license: str = Field(description="« oui » si un permis B est indiqué, sinon vide")


class LlmHeadline(BaseModel):
    current_title: str = Field(description="Titre du CV ou poste actuel")
    summary: str = Field(description="Accroche, recopiée")
    years_of_experience: str = Field(description="Nombre d'années, ex. « 3 » ou « 1.5 »")
    seniority: str = Field(description="Junior, Confirmé, Senior ou Expert si écrit")


class LlmEducation(BaseModel):
    degree: str
    field: str
    school: str
    city: str
    start_date: str = Field(description="AAAA-MM ou AAAA")
    end_date: str = Field(description="AAAA-MM ou AAAA")
    in_progress: bool
    level: str = Field(description="Bac, Bac+2, Bac+3, Bac+4, Bac+5 ou Doctorat")
    work_study: bool = Field(description="Formation en alternance")
    honours: str
    description: str


class LlmExperience(BaseModel):
    job_title: str
    company: str
    sector: str
    city: str
    contract_type: str = Field(
        description="CDI, CDD, Stage, Alternance, Freelance, Intérim ou Fonction publique"
    )
    start_date: str = Field(description="AAAA-MM ou AAAA")
    end_date: str = Field(description="AAAA-MM ou AAAA ; vide si poste actuel")
    current: bool
    description: str
    achievements: list[str]
    technologies: list[str]


class LlmProject(BaseModel):
    name: str
    context: str = Field(description="Personnel, Études, Professionnel ou Open source")
    description: str
    technologies: list[str]
    url: str


class LlmCertification(BaseModel):
    name: str
    issuer: str
    obtained_date: str
    expiry_date: str
    credential_id: str
    url: str


class LlmSkill(BaseModel):
    name: str
    level: str = Field(description="Notions, Intermédiaire, Avancé ou Expert, si écrit")
    years: str = Field(description="Années de pratique, si écrites")
    evidence: str = Field(description="Poste, projet ou formation où elle est utilisée")


class LlmLanguage(BaseModel):
    language: str
    level: str = Field(description="Natif, C2, C1, B2, B1, A2, A1 ou le terme écrit")
    certificate: str = Field(description="TOEIC 850, IELTS 7...")


class LlmVolunteering(BaseModel):
    role: str
    organization: str
    start_date: str
    end_date: str
    description: str


class LlmCv(BaseModel):
    identity: LlmIdentity
    headline: LlmHeadline
    education: list[LlmEducation]
    experiences: list[LlmExperience]
    projects: list[LlmProject]
    certifications: list[LlmCertification]
    hard_skills: list[LlmSkill] = Field(description="Compétences techniques")
    soft_skills: list[LlmSkill] = Field(description="Savoir-être écrits dans le CV")
    languages: list[LlmLanguage]
    volunteering: list[LlmVolunteering]
    interests: list[str]
    awards: list[str]
    publications: list[str]


class FieldChange(BaseModel):
    section: Literal["identity", "headline", "job_search"]
    field: str = Field(description="Nom exact du champ dans le profil")
    value: str = Field(description="Nouvelle valeur ; pour une liste, éléments séparés par ;")


class LlmProfileUpdate(BaseModel):
    reply: str = Field(description="Réponse affichée au candidat")
    field_changes: list[FieldChange]
    add_education: list[LlmEducation]
    add_experiences: list[LlmExperience]
    add_projects: list[LlmProject]
    add_certifications: list[LlmCertification]
    add_hard_skills: list[LlmSkill]
    add_soft_skills: list[LlmSkill]
    add_languages: list[LlmLanguage]


# --- Conversion ------------------------------------------------------------------------


def _number(value: str) -> float | None:
    match = re.search(r"\d+(?:[.,]\d+)?", value or "")
    return float(match.group(0).replace(",", ".")) if match else None


def _yes(value: str) -> bool | None:
    text = (value or "").strip().lower()
    if text in ("oui", "yes", "true", "vrai"):
        return True
    if text in ("non", "no", "false", "faux"):
        return False
    return None


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        return [
            _blank_to_none(item)
            for item in value
            if not (isinstance(item, str) and not item.strip())
        ]
    if isinstance(value, dict):
        return {key: _blank_to_none(item) for key, item in value.items()}
    return value


def _skill(skill: LlmSkill, source: str) -> dict[str, Any]:
    data = _blank_to_none(skill.model_dump())
    data["years"] = _number(skill.years)
    data["source"] = source
    return data


def _sections(data: Any, source: str) -> dict[str, Any]:
    """Listes communes au CV et aux ajouts du chat, au format du profil."""
    prefix = "add_" if isinstance(data, LlmProfileUpdate) else ""
    get = lambda name: getattr(data, prefix + name)  # noqa: E731
    certifications = [
        {**_blank_to_none(c.model_dump()), "source": source} for c in get("certifications")
    ]
    return {
        "education": [_blank_to_none(e.model_dump()) for e in get("education")],
        "experiences": [_blank_to_none(e.model_dump()) for e in get("experiences")],
        "projects": [_blank_to_none(p.model_dump()) for p in get("projects")],
        "certifications": certifications,
        "hard_skills": [_skill(s, source) for s in get("hard_skills")],
        "soft_skills": [_skill(s, source) for s in get("soft_skills")],
        "languages": [_blank_to_none(lang.model_dump()) for lang in get("languages")],
    }


def to_cv_data(cv: LlmCv) -> CvData:
    identity = _blank_to_none(cv.identity.model_dump())
    identity["driving_license"] = _yes(cv.identity.driving_license)
    headline = _blank_to_none(cv.headline.model_dump())
    headline["years_of_experience"] = _number(cv.headline.years_of_experience)
    return CvData(
        identity=Identity(**identity),
        headline=Headline(**headline),
        volunteering=[_blank_to_none(v.model_dump()) for v in cv.volunteering],
        interests=_blank_to_none(cv.interests),
        awards=_blank_to_none(cv.awards),
        publications=_blank_to_none(cv.publications),
        **_sections(cv, "cv"),
    )


SECTION_MODELS: dict[str, type[BaseModel]] = {
    "identity": Identity,
    "headline": Headline,
    "job_search": JobSearch,
}


def _coerce(model: type[BaseModel], field: str, value: str, current: Any) -> Any:
    annotation = model.model_fields[field].annotation
    args = set(get_args(annotation)) or {annotation}
    if get_origin(annotation) is list:
        items = [item.strip() for item in re.split(r"[;\n]", value) if item.strip()]
        return list(dict.fromkeys([*(current or []), *items]))
    if bool in args:
        return _yes(value)
    if int in args:
        number = _number(value.replace(" ", ""))
        return int(number) if number is not None else None
    if float in args:
        return _number(value)
    return value.strip() or None


def field_updates(profile: CandidateProfile, changes: list[FieldChange]) -> dict[str, dict]:
    """{section: {champ: valeur}} ; les champs inconnus et valeurs vides sont ignorés."""
    updates: dict[str, dict[str, Any]] = {}
    for change in changes:
        model = SECTION_MODELS[change.section]
        if change.field not in model.model_fields:
            continue
        current = getattr(getattr(profile, change.section), change.field)
        value = _coerce(model, change.field, change.value, current)
        if value not in (None, [], ""):
            updates.setdefault(change.section, {})[change.field] = value
    return updates


def to_update_fields(profile: CandidateProfile, update: LlmProfileUpdate) -> dict[str, Any]:
    """Champs de app.profile.llm.ProfileUpdate."""
    sections = _sections(update, "utilisateur")
    fields: dict[str, Any] = {f"add_{name}": items for name, items in sections.items()}
    for section, values in field_updates(profile, update.field_changes).items():
        fields[f"set_{section}"] = SECTION_MODELS[section](**values)
    return {"reply": update.reply, **fields}
