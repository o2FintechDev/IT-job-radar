"""Profil maître du candidat : tout ce qu'un recruteur peut demander, en JSON structuré.

Le CV n'est lu qu'une fois : ses informations sont rangées ici, puis complétées par le
chatbot. Les CV et lettres adaptés aux offres seront générés à partir de ce profil, sans
relire le CV, et uniquement à partir de ce qu'il contient (aucune compétence inventée).
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

# Origine d'une information : lue dans le CV, saisie par l'utilisateur, ou suggestion
# du chatbot confirmée par l'utilisateur.
Source = Literal["cv", "utilisateur", "suggestion"]


class Identity(BaseModel):
    first_name: str | None = Field(None, description="Prénom")
    last_name: str | None = Field(None, description="Nom de famille")
    email: str | None = None
    phone: str | None = Field(None, description="Numéro de téléphone")
    address: str | None = Field(None, description="Adresse postale (rue), si présente")
    city: str | None = Field(None, description="Ville de résidence")
    postal_code: str | None = None
    country: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = Field(None, description="Site personnel ou portfolio")
    driving_license: bool | None = Field(None, description="Permis B")
    has_vehicle: bool | None = Field(None, description="Véhiculé")
    work_authorization: str | None = Field(
        None, description="Autorisation de travail en France (nationalité UE, titre de séjour...)"
    )


class Headline(BaseModel):
    current_title: str | None = Field(None, description="Intitulé du poste actuel ou visé du CV")
    summary: str | None = Field(None, description="Accroche / résumé du profil")
    years_of_experience: float | None = Field(
        None, description="Années d'expérience professionnelle (hors stages si précisé)"
    )
    seniority: str | None = Field(None, description="Junior, confirmé, senior, expert")


class Education(BaseModel):
    degree: str | None = Field(None, description="Diplôme (ex. Master, BTS SIO, Licence pro)")
    field: str | None = Field(None, description="Spécialité / domaine")
    school: str | None = Field(None, description="Établissement")
    city: str | None = None
    start_date: str | None = Field(None, description="Début, format AAAA-MM ou AAAA")
    end_date: str | None = Field(None, description="Fin, format AAAA-MM ou AAAA")
    in_progress: bool = False
    level: str | None = Field(None, description="Niveau : Bac, Bac+2, Bac+3, Bac+5, Doctorat")
    work_study: bool = Field(False, description="Formation en alternance")
    honours: str | None = Field(None, description="Mention")
    description: str | None = Field(None, description="Matières, projets, mémoire")


class Experience(BaseModel):
    job_title: str | None = Field(None, description="Intitulé du poste")
    company: str | None = None
    sector: str | None = Field(None, description="Secteur d'activité de l'entreprise")
    city: str | None = None
    contract_type: str | None = Field(
        None, description="CDI, CDD, Stage, Alternance, Freelance, Intérim, Fonction publique"
    )
    start_date: str | None = Field(None, description="Début, format AAAA-MM ou AAAA")
    end_date: str | None = Field(None, description="Fin, format AAAA-MM ou AAAA")
    current: bool = Field(False, description="Poste occupé actuellement")
    description: str | None = Field(None, description="Missions")
    achievements: list[str] = Field(
        default_factory=list, description="Réalisations concrètes, chiffrées si possible"
    )
    technologies: list[str] = Field(default_factory=list, description="Outils et technologies")
    team_size: int | None = Field(None, description="Taille de l'équipe")
    management: bool | None = Field(None, description="Encadrement d'une équipe")


class Project(BaseModel):
    name: str | None = None
    context: str | None = Field(None, description="Personnel, études, professionnel, open source")
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)
    url: str | None = None


class Certification(BaseModel):
    name: str | None = None
    issuer: str | None = Field(None, description="Organisme (Microsoft, AWS, PMI...)")
    obtained_date: str | None = Field(None, description="Date d'obtention, AAAA-MM ou AAAA")
    expiry_date: str | None = None
    credential_id: str | None = Field(None, description="Numéro de certificat")
    url: str | None = Field(None, description="Lien de vérification")
    # Une certification sans lien avec les postes visés est conservée, mais n'est pas
    # mise en avant dans les CV adaptés.
    relevant: bool | None = Field(None, description="En lien avec les postes IT visés")
    relevance_reason: str | None = None
    relevance_set_by_user: bool = False
    source: Source = "cv"


class Skill(BaseModel):
    name: str
    category: str | None = Field(None, description="Langage, data, cloud, outil...")
    level: str | None = Field(None, description="Notions, intermédiaire, avancé, expert")
    years: float | None = Field(None, description="Années de pratique")
    evidence: str | None = Field(
        None, description="Où la compétence a été utilisée (poste, projet, formation)"
    )
    source: Source = "cv"


class Language(BaseModel):
    language: str
    level: str | None = Field(
        None, description="Natif, C2, C1, B2, B1, A2, A1 ou équivalent (courant, scolaire)"
    )
    certificate: str | None = Field(None, description="TOEIC 850, IELTS 7...")


class Volunteering(BaseModel):
    role: str | None = None
    organization: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    description: str | None = None


class JobSearch(BaseModel):
    """Critères de recherche : servent au matching, pas au CV."""

    target_roles: list[str] = Field(default_factory=list, description="Postes visés")
    contract_types: list[str] = Field(default_factory=list, description="Contrats acceptés")
    locations: list[str] = Field(
        default_factory=list, description="Villes, départements ou régions acceptés"
    )
    mobility: str | None = Field(
        None, description="Rayon de mobilité, national, international, déménagement possible"
    )
    remote_preference: str | None = Field(
        None, description="Sur site, hybride, télétravail complet, indifférent"
    )
    salary_min: int | None = Field(None, description="Salaire annuel brut minimum (euros)")
    salary_target: int | None = Field(None, description="Salaire annuel brut souhaité (euros)")
    availability: str | None = Field(None, description="Disponibilité : immédiate, date, préavis")
    notice_period: str | None = Field(None, description="Durée du préavis")
    sectors_wanted: list[str] = Field(default_factory=list)
    sectors_excluded: list[str] = Field(default_factory=list)
    companies_excluded: list[str] = Field(default_factory=list)
    company_size: str | None = Field(
        None, description="Start-up, PME, ETI, grand groupe, secteur public, indifférent"
    )
    travel_ok: bool | None = Field(None, description="Accepte les déplacements")

    @field_validator("target_roles", "locations", "companies_excluded")
    @classmethod
    def _split_lines(cls, values: list[str]) -> list[str]:
        """« Data Analyst, Data Engineer » saisi sur une seule ligne vaut deux éléments."""
        parts = (part.strip() for value in values for part in re.split(r"[,;\n]", value))
        return list(dict.fromkeys(part for part in parts if part))


class CvData(BaseModel):
    """Ce que le LLM extrait du CV (aucun champ de suivi interne)."""

    identity: Identity = Field(default_factory=Identity)
    headline: Headline = Field(default_factory=Headline)
    education: list[Education] = Field(default_factory=list)
    experiences: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    hard_skills: list[Skill] = Field(default_factory=list, description="Compétences techniques")
    soft_skills: list[Skill] = Field(
        default_factory=list, description="Savoir-être (rigueur, travail en équipe...)"
    )
    languages: list[Language] = Field(default_factory=list)
    volunteering: list[Volunteering] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list, description="Centres d'intérêt")
    awards: list[str] = Field(default_factory=list, description="Prix, distinctions, concours")
    publications: list[str] = Field(default_factory=list)


class CandidateProfile(CvData):
    job_search: JobSearch = Field(default_factory=JobSearch)
    # Sections que l'utilisateur a déclarées vides (« Aucune certification »).
    confirmed_empty: list[str] = Field(default_factory=list)
    # Compétences proposées par le chatbot et refusées : ne plus les proposer.
    rejected_suggestions: list[str] = Field(default_factory=list)
    # Réponses du chatbot guidé (question -> réponse), pour ne pas reposer une question.
    assistant_state: dict[str, bool | str] = Field(default_factory=dict)


LIST_SECTIONS = (
    "education",
    "experiences",
    "projects",
    "certifications",
    "languages",
    "volunteering",
)

EMPTY_LABELS = {
    "education": "Aucune formation diplômante",
    "experiences": "Aucune expérience professionnelle",
    "projects": "Aucun projet personnel",
    "certifications": "Aucune certification",
    "languages": "Aucune langue étrangère",
    "volunteering": "Aucune activité bénévole",
}
