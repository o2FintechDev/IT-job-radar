"""Chatbot guidé : repère les champs vides du profil et pose une question à la fois.

Les questions et le traitement des réponses sont écrits en code (pas de LLM) : le
déroulé est prévisible, gratuit, et n'ajoute au profil que ce que l'utilisateur
a répondu. Le LLM ne sert qu'aux messages libres (voir app.profile.llm).
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.profile.relevance import refresh_relevance
from app.profile.schema import (
    EMPTY_LABELS,
    CandidateProfile,
    Certification,
    Education,
    Experience,
    Language,
    Project,
    Skill,
    Volunteering,
)
from app.profile.service import add_skills
from app.profile.skills import load_catalog

FieldType = Literal[
    "text", "textarea", "email", "tel", "url", "month", "number", "checkbox", "select",
    "multiselect", "list",
]  # fmt: skip


class FieldSpec(BaseModel):
    name: str
    label: str
    type: FieldType = "text"
    options: list[str] = Field(default_factory=list)
    required: bool = False
    placeholder: str | None = None
    value: Any = None


class Choice(BaseModel):
    value: str
    label: str
    hint: str | None = None


class Question(BaseModel):
    id: str
    section: str
    prompt: str
    help: str | None = None
    kind: Literal["yes_no", "form", "choices", "text"]
    fields: list[FieldSpec] = Field(default_factory=list)
    choices: list[Choice] = Field(default_factory=list)
    skippable: bool = True


class Answer(BaseModel):
    question_id: str
    value: Any = None
    skip: bool = False


class AnswerError(ValueError):
    pass


CONTRACTS = ["CDI", "CDD", "Alternance", "Stage", "Freelance", "Intérim", "Fonction publique"]
REMOTE = ["Sur site", "Hybride", "Télétravail complet", "Indifférent"]
LEVELS = ["Notions", "Intermédiaire", "Avancé", "Expert"]
LANGUAGE_LEVELS = ["Natif", "C2", "C1", "B2", "B1", "A2", "A1"]
COMPANY_SIZES = ["Indifférent", "Start-up", "PME", "ETI", "Grand groupe", "Secteur public"]
SOFT_SKILLS = [
    "Rigueur", "Autonomie", "Travail en équipe", "Communication", "Esprit d'analyse",
    "Curiosité", "Adaptabilité", "Organisation", "Résolution de problèmes", "Pédagogie",
    "Sens du service", "Gestion du stress", "Leadership", "Esprit d'initiative",
]  # fmt: skip
ANOTHER = FieldSpec(name="another", label="J'en ai une autre à ajouter", type="checkbox")

SECTION_FORMS: dict[str, tuple[str, str, type[BaseModel], list[FieldSpec]]] = {
    # section: (question oui/non, question du formulaire, modèle, champs)
    "experiences": (
        "As-tu déjà une expérience professionnelle (CDI, CDD, stage, alternance, job) ?",
        "Décris cette expérience.",
        Experience,
        [
            FieldSpec(name="job_title", label="Intitulé du poste", required=True),
            FieldSpec(name="company", label="Entreprise", required=True),
            FieldSpec(name="contract_type", label="Contrat", type="select", options=CONTRACTS),
            FieldSpec(name="city", label="Ville"),
            FieldSpec(name="start_date", label="Début", type="month"),
            FieldSpec(name="end_date", label="Fin", type="month"),
            FieldSpec(name="current", label="Poste actuel", type="checkbox"),
            FieldSpec(name="description", label="Missions", type="textarea"),
            FieldSpec(name="technologies", label="Technologies et outils", type="list",
                      placeholder="Python, SQL, Jira"),
            FieldSpec(name="achievements", label="Réalisations (une par ligne)", type="list"),
        ],
    ),
    "education": (
        "As-tu un diplôme ou une formation à indiquer ?",
        "Décris ce diplôme ou cette formation.",
        Education,
        [
            FieldSpec(name="degree", label="Diplôme", required=True,
                      placeholder="Master, BTS SIO, titre RNCP..."),
            FieldSpec(name="field", label="Spécialité"),
            FieldSpec(name="school", label="Établissement"),
            FieldSpec(name="level", label="Niveau", type="select",
                      options=["Bac", "Bac+2", "Bac+3", "Bac+4", "Bac+5", "Doctorat"]),
            FieldSpec(name="start_date", label="Début", type="month"),
            FieldSpec(name="end_date", label="Fin", type="month"),
            FieldSpec(name="in_progress", label="En cours", type="checkbox"),
            FieldSpec(name="work_study", label="En alternance", type="checkbox"),
        ],
    ),
    "certifications": (
        "As-tu des certifications (Microsoft, AWS, Scrum, TOEIC, Pix, etc.) ?",
        "Renseigne la certification.",
        Certification,
        [
            FieldSpec(name="name", label="Nom de la certification", required=True),
            FieldSpec(name="issuer", label="Organisme"),
            FieldSpec(name="obtained_date", label="Date d'obtention", type="month"),
            FieldSpec(name="expiry_date", label="Date d'expiration", type="month"),
            FieldSpec(name="credential_id", label="Numéro de certificat"),
            FieldSpec(name="url", label="Lien de vérification", type="url"),
        ],
    ),
    "languages": (
        "Parles-tu d'autres langues que le français ?",
        "Indique la langue et ton niveau.",
        Language,
        [
            FieldSpec(name="language", label="Langue", required=True),
            FieldSpec(name="level", label="Niveau", type="select", options=LANGUAGE_LEVELS),
            FieldSpec(name="certificate", label="Test ou certificat", placeholder="TOEIC 850"),
        ],
    ),
    "projects": (
        "As-tu réalisé des projets personnels, d'études ou open source à valoriser ?",
        "Décris ce projet.",
        Project,
        [
            FieldSpec(name="name", label="Nom du projet", required=True),
            FieldSpec(name="context", label="Contexte", type="select",
                      options=["Personnel", "Études", "Professionnel", "Open source"]),
            FieldSpec(name="description", label="Description", type="textarea"),
            FieldSpec(name="technologies", label="Technologies", type="list"),
            FieldSpec(name="url", label="Lien (GitHub, démo)", type="url"),
        ],
    ),
    "volunteering": (
        "As-tu une activité bénévole ou associative ?",
        "Décris cette activité.",
        Volunteering,
        [
            FieldSpec(name="role", label="Rôle", required=True),
            FieldSpec(name="organization", label="Association"),
            FieldSpec(name="description", label="Description", type="textarea"),
        ],
    ),
}  # fmt: skip
SECTION_ORDER = ("experiences", "education", "certifications", "languages", "projects")


def _key(*parts: str | None) -> str:
    return hashlib.sha1("|".join(p or "" for p in parts).encode()).hexdigest()[:10]


def _asked(profile: CandidateProfile, question_id: str) -> bool:
    return question_id in profile.assistant_state


def _owned_skills(profile: CandidateProfile) -> list[str]:
    return [skill.name for skill in profile.hard_skills]


# --- Questions -----------------------------------------------------------------------


def _identity_question(profile: CandidateProfile) -> Question | None:
    identity = profile.identity
    fields = [
        ("first_name", "Prénom", "text"),
        ("last_name", "Nom", "text"),
        ("email", "E-mail", "email"),
        ("phone", "Téléphone", "tel"),
        ("city", "Ville", "text"),
        ("postal_code", "Code postal", "text"),
    ]
    missing = [name for name, _, _ in fields if not getattr(identity, name)]
    if not missing or _asked(profile, "identity.contact"):
        return None
    return Question(
        id="identity.contact",
        section="identity",
        prompt="Il me manque quelques coordonnées pour tes candidatures.",
        kind="form",
        fields=[
            FieldSpec(
                name=n, label=label, type=t, value=getattr(identity, n), required=n in missing
            )
            for n, label, t in fields
        ],
    )


def _targets_question(profile: CandidateProfile) -> Question | None:
    search = profile.job_search
    if search.target_roles or _asked(profile, "job_search.targets"):
        return None
    return Question(
        id="job_search.targets",
        section="job_search",
        prompt="Quels postes cherches-tu, et où ?",
        help="Ces critères servent à trier les offres ; ils n'apparaissent pas sur le CV.",
        kind="form",
        fields=[
            FieldSpec(name="target_roles", label="Postes visés", type="list", required=True,
                      placeholder="Développeur Python, Data Analyst",
                      value=[title] if (title := profile.headline.current_title) else None),
            FieldSpec(name="contract_types", label="Contrats acceptés", type="multiselect",
                      options=CONTRACTS),
            FieldSpec(name="locations", label="Villes, départements ou régions", type="list",
                      value=[profile.identity.city] if profile.identity.city else None),
            FieldSpec(name="remote_preference", label="Télétravail", type="select", options=REMOTE),
        ],
    )  # fmt: skip


def _conditions_question(profile: CandidateProfile) -> Question | None:
    search = profile.job_search
    if _asked(profile, "job_search.conditions") or (search.salary_min and search.availability):
        return None
    return Question(
        id="job_search.conditions",
        section="job_search",
        prompt="Parlons conditions : salaire, disponibilité, mobilité.",
        kind="form",
        fields=[
            FieldSpec(name="salary_min", label="Salaire annuel brut minimum (€)", type="number"),
            FieldSpec(name="salary_target", label="Salaire annuel brut souhaité (€)",
                      type="number"),
            FieldSpec(name="availability", label="Disponibilité",
                      placeholder="Immédiate, 1er mars, préavis de 3 mois"),
            FieldSpec(name="mobility", label="Mobilité", placeholder="30 km autour de Lyon"),
            FieldSpec(name="company_size", label="Type d'entreprise", type="select",
                      options=COMPANY_SIZES),
            FieldSpec(name="travel_ok", label="J'accepte des déplacements", type="checkbox"),
        ],
    )  # fmt: skip


def _section_question(profile: CandidateProfile, section: str) -> Question | None:
    yes_no_prompt, form_prompt, _, fields = SECTION_FORMS[section]
    has = profile.assistant_state.get(f"{section}.has")
    if has is True:  # « oui » : formulaire, répété tant que l'utilisateur en a d'autres
        return Question(
            id=f"{section}.add",
            section=section,
            prompt=form_prompt,
            kind="form",
            fields=[*fields, ANOTHER],
        )
    if has is not None or getattr(profile, section) or section in profile.confirmed_empty:
        return None
    return Question(id=f"{section}.has", section=section, prompt=yes_no_prompt, kind="yes_no")


def _technologies_question(profile: CandidateProfile) -> Question | None:
    for experience in profile.experiences:
        question_id = f"experiences.tech.{_key(experience.job_title, experience.company)}"
        if experience.technologies or _asked(profile, question_id):
            continue
        where = " chez ".join(filter(None, [experience.job_title, experience.company]))
        return Question(
            id=question_id,
            section="experiences",
            prompt=f"Quels outils et technologies as-tu utilisés ({where}) ?",
            help="Sépare-les par des virgules : ils seront aussi ajoutés à tes compétences.",
            kind="text",
        )
    return None


def _soft_skills_question(profile: CandidateProfile) -> Question | None:
    if len(profile.soft_skills) >= 3 or _asked(profile, "soft_skills"):
        return None
    owned = {skill.name.lower() for skill in profile.soft_skills}
    return Question(
        id="soft_skills",
        section="soft_skills",
        prompt="Quelles qualités te décrivent le mieux au travail ? (3 à 5)",
        help="Choisis celles que tu peux illustrer par un exemple en entretien.",
        kind="choices",
        choices=[Choice(value=s, label=s) for s in SOFT_SKILLS if s.lower() not in owned],
    )


def _suggestions_question(profile: CandidateProfile) -> Question | None:
    if _asked(profile, "skills.suggest.stop"):
        return None
    suggestions = load_catalog().suggestions(_owned_skills(profile), profile.rejected_suggestions)
    if not suggestions:
        return None
    sources = sorted({name for _, because in suggestions for name in because})
    return Question(
        id="skills.suggest",
        section="hard_skills",
        prompt=(
            f"Tu as indiqué {', '.join(sources[:4])}. As-tu aussi pratiqué l'une de ces "
            "compétences ? Coche uniquement celles que tu as réellement utilisées."
        ),
        help="Les compétences non cochées ne seront plus proposées.",
        kind="choices",
        choices=[
            Choice(value=name, label=name, hint=f"souvent associé à {', '.join(because)}")
            for name, because in suggestions
        ],
    )


def _levels_question(profile: CandidateProfile) -> Question | None:
    if _asked(profile, "skills.levels"):
        return None
    without_level = [skill for skill in profile.hard_skills if not skill.level][:15]
    if len(without_level) < 2:
        return None
    return Question(
        id="skills.levels",
        section="hard_skills",
        prompt="Quel est ton niveau sur ces compétences ?",
        help="Sois honnête : le niveau servira à juger si une offre te correspond.",
        kind="form",
        fields=[
            FieldSpec(name=skill.name, label=skill.name, type="select", options=LEVELS)
            for skill in without_level
        ],
    )


def _extras_question(profile: CandidateProfile) -> Question | None:
    identity = profile.identity
    if _asked(profile, "identity.extra") or (
        identity.driving_license is not None and identity.linkedin_url
    ):
        return None
    return Question(
        id="identity.extra",
        section="identity",
        prompt="Quelques informations souvent demandées dans les formulaires de candidature.",
        kind="form",
        fields=[
            FieldSpec(name="linkedin_url", label="Profil LinkedIn", type="url",
                      value=identity.linkedin_url),
            FieldSpec(name="github_url", label="GitHub", type="url", value=identity.github_url),
            FieldSpec(name="portfolio_url", label="Portfolio", type="url",
                      value=identity.portfolio_url),
            FieldSpec(name="driving_license", label="Permis B", type="checkbox",
                      value=identity.driving_license),
            FieldSpec(name="has_vehicle", label="Véhiculé(e)", type="checkbox",
                      value=identity.has_vehicle),
            FieldSpec(name="work_authorization", label="Autorisation de travail en France",
                      type="select", options=["Nationalité UE/EEE", "Titre de séjour", "À obtenir"],
                      value=identity.work_authorization),
        ],
    )  # fmt: skip


def _summary_question(profile: CandidateProfile) -> Question | None:
    if profile.headline.summary or _asked(profile, "headline.summary"):
        return None
    return Question(
        id="headline.summary",
        section="headline",
        prompt="Présente-toi en deux ou trois phrases : ce que tu sais faire, ce que tu cherches.",
        help="Cette accroche sera reprise et adaptée à chaque offre.",
        kind="text",
    )


def next_question(profile: CandidateProfile) -> Question | None:
    builders = [
        _identity_question,
        _targets_question,
        *[lambda p, s=section: _section_question(p, s) for section in SECTION_ORDER],
        _technologies_question,
        _suggestions_question,
        _levels_question,
        _soft_skills_question,
        _conditions_question,
        _extras_question,
        _summary_question,
    ]
    for build in builders:
        question = build(profile)
        if question is not None:
            return question
    return None


def find_question(profile: CandidateProfile, question_id: str) -> Question | None:
    question = next_question(profile)
    return question if question and question.id == question_id else None


# --- Réponses -----------------------------------------------------------------------


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = value.replace("\n", ",").split(",")
    return [str(item).strip() for item in value if str(item).strip()]


def _form_values(question: Question, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AnswerError("Réponse attendue : un formulaire.")
    values: dict[str, Any] = {}
    for spec in question.fields:
        raw = value.get(spec.name)
        if spec.type in ("list", "multiselect"):
            values[spec.name] = _as_list(raw)
        elif spec.type == "checkbox":
            values[spec.name] = bool(raw)
        elif spec.type == "number":
            values[spec.name] = int(raw) if str(raw or "").strip().isdigit() else None
        else:
            values[spec.name] = str(raw).strip() if raw not in (None, "") else None
        if spec.required and values[spec.name] in (None, [], ""):
            raise AnswerError(f"Le champ « {spec.label} » est obligatoire.")
    return values


def _apply_section_form(profile: CandidateProfile, section: str, values: dict[str, Any]) -> None:
    _, _, model, _ = SECTION_FORMS[section]
    another = values.pop("another", False)
    item = model(**{**values, **({"source": "utilisateur"} if section == "certifications" else {})})
    getattr(profile, section).append(item)
    if section in ("experiences", "projects") and values.get("technologies"):
        evidence = values.get("job_title") or values.get("name")
        profile.hard_skills = add_skills(
            profile.hard_skills,
            [
                Skill(name=t, evidence=evidence, source="utilisateur")
                for t in values["technologies"]
            ],
        )
    if not another:
        profile.assistant_state[f"{section}.has"] = "done"


def apply_answer(profile: CandidateProfile, answer: Answer) -> CandidateProfile:
    question = find_question(profile, answer.question_id)
    if question is None:
        raise AnswerError("Cette question n'est plus d'actualité : recharge la page.")
    profile = profile.model_copy(deep=True)
    state = profile.assistant_state
    qid = question.id

    if answer.skip:
        state["skills.suggest.stop" if qid == "skills.suggest" else qid] = "skipped"
        if qid.endswith(".add"):
            state[f"{question.section}.has"] = "skipped"
        return profile

    if question.kind == "yes_no":
        if not isinstance(answer.value, bool):
            raise AnswerError("Réponse attendue : oui ou non.")
        state[qid] = answer.value
        if answer.value is False:
            # « Non » est une réponse : le champ vaut « Aucune certification », etc.
            profile.confirmed_empty.append(question.section)
        return profile

    if qid.endswith(".add"):
        _apply_section_form(profile, question.section, _form_values(question, answer.value))
    elif qid == "identity.contact" or qid == "identity.extra":
        values = {k: v for k, v in _form_values(question, answer.value).items() if v is not None}
        profile.identity = profile.identity.model_copy(update=values)
        state[qid] = True
    elif qid in ("job_search.targets", "job_search.conditions"):
        values = {
            k: v for k, v in _form_values(question, answer.value).items() if v not in (None, [])
        }
        profile.job_search = profile.job_search.model_copy(update=values)
        state[qid] = True
    elif qid == "skills.levels":
        levels = _form_values(question, answer.value)
        for skill in profile.hard_skills:
            if levels.get(skill.name):
                skill.level = levels[skill.name]
        state[qid] = True
    elif qid.startswith("experiences.tech."):
        technologies = _as_list(answer.value)
        if not technologies:
            raise AnswerError("Indique au moins un outil, ou passe la question.")
        for experience in profile.experiences:
            if qid.endswith(_key(experience.job_title, experience.company)):
                experience.technologies = technologies
                profile.hard_skills = add_skills(
                    profile.hard_skills,
                    [Skill(name=t, evidence=experience.job_title, source="utilisateur")
                     for t in technologies],
                )  # fmt: skip
        state[qid] = True
    elif qid == "skills.suggest":
        selected = set(_as_list(answer.value))
        offered = [choice.value for choice in question.choices]
        catalog = load_catalog()
        profile.hard_skills = add_skills(
            profile.hard_skills,
            [
                Skill(name=name, category=catalog.get(name).category if catalog.get(name) else None,
                      source="suggestion")
                for name in offered if name in selected
            ],
        )  # fmt: skip
        profile.rejected_suggestions += [name for name in offered if name not in selected]
    elif qid == "soft_skills":
        chosen = _as_list(answer.value)
        profile.soft_skills = add_skills(
            profile.soft_skills, [Skill(name=name, source="utilisateur") for name in chosen]
        )
        state[qid] = True
    elif qid == "headline.summary":
        text = str(answer.value or "").strip()
        if not text:
            raise AnswerError("Écris quelques mots, ou passe la question.")
        profile.headline.summary = text
        state[qid] = True
    else:  # pragma: no cover - toutes les questions sont traitées ci-dessus
        raise AnswerError("Question inconnue.")

    profile.confirmed_empty = [s for s in profile.confirmed_empty if not getattr(profile, s)]
    return refresh_relevance(profile)


def restart(profile: CandidateProfile) -> CandidateProfile:
    """Repose les questions passées (« plus tard »)."""
    profile = profile.model_copy(deep=True)
    skipped = [key for key, value in profile.assistant_state.items() if value == "skipped"]
    for key in skipped:
        del profile.assistant_state[key]
    return profile


# --- Complétude ------------------------------------------------------------------------


def completeness(profile: CandidateProfile) -> dict[str, Any]:
    """Score de 0 à 100 et liste des éléments manquants, pour la barre de progression."""

    def section_done(section: str) -> bool:
        return bool(getattr(profile, section)) or section in profile.confirmed_empty

    identity = profile.identity
    checks = {
        "Prénom et nom": bool(identity.first_name and identity.last_name),
        "E-mail": bool(identity.email),
        "Téléphone": bool(identity.phone),
        "Ville": bool(identity.city),
        "Postes visés": bool(profile.job_search.target_roles),
        "Contrats acceptés": bool(profile.job_search.contract_types),
        "Expériences": section_done("experiences"),
        "Formations": section_done("education"),
        "Certifications": section_done("certifications"),
        "Langues": section_done("languages"),
        "Compétences techniques (5 ou plus)": len(profile.hard_skills) >= 5,
        "Niveaux des compétences": bool(profile.hard_skills)
        and all(skill.level for skill in profile.hard_skills),
        "Savoir-être (3 ou plus)": len(profile.soft_skills) >= 3,
        "Accroche": bool(profile.headline.summary),
        "Salaire minimum": bool(profile.job_search.salary_min),
        "Disponibilité": bool(profile.job_search.availability),
    }
    done = sum(checks.values())
    return {
        "score": round(100 * done / len(checks)),
        "missing": [label for label, ok in checks.items() if not ok],
        "empty_sections": {
            s: EMPTY_LABELS[s] for s in profile.confirmed_empty if s in EMPTY_LABELS
        },
    }
