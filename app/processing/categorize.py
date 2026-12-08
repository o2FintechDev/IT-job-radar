"""Classement des offres par famille de métiers IT, à partir du titre.

Le titre est plus fiable que la description, qui cite souvent « outils informatiques »
pour des postes qui n'ont rien d'IT. Une offre sans catégorie n'est pas une offre IT.
"""

from __future__ import annotations

from app.processing.clean_jobs import normalize_text

# Mots (comparés mot à mot) et expressions (recherchées telles quelles), sans accents.
CATEGORIES: dict[str, tuple[str, ...]] = {
    "developpement": (
        "developpeur", "developpeuse", "developer", "dev", "software", "logiciel", "logiciels",
        "full stack", "fullstack", "backend", "back end", "frontend", "front end", "mobile",
        "ios", "android", "java", "python", "javascript", "typescript", "react", "angular",
        "php", "net", "c++", "golang", "tech lead", "lead dev", "integrateur", "programmeur",
    ),
    "data_ia": (
        "data", "donnees", "bi", "business intelligence", "machine learning", "ml", "ia", "ai",
        "intelligence artificielle", "analytics", "mlops", "dataops", "statisticien",
        "statisticienne", "sig", "geomatique", "geomaticien", "llm", "deep learning",
    ),
    "devops_cloud": (
        "devops", "sre", "cloud", "kubernetes", "platform engineer", "infrastructure as code",
        "devsecops", "finops",
    ),
    "infra_reseau": (
        "systeme", "systemes", "reseau", "reseaux", "sysadmin", "infrastructure",
        "infrastructures", "telecom", "telecoms", "exploitation informatique",
        "production informatique", "administrateur", "administratrice", "datacenter",
    ),
    "cybersecurite": (
        "cyber", "cybersecurite", "cybersecurity", "ssi", "rssi", "soc", "pentest",
        "pentester", "securite informatique", "securite des systemes", "iam", "security",
    ),
    "support": (
        "support informatique", "helpdesk", "help desk", "service desk",
        "technicien informatique", "technicienne informatique", "poste de travail",
        "support utilisateurs", "support technique", "technical support", "support engineer",
        "support engineering",
    ),
    "gestion_projet_si": (
        "chef de projet informatique", "chef de projet it", "product owner",
        "product manager", "scrum master", "moa", "amoa", "moe", "business analyst",
        "consultant fonctionnel", "erp", "sap", "dsi", "architecte", "urbaniste",
        "salesforce", "servicenow",
    ),
    "qa_test": ("qa", "test", "tests", "testeur", "recette", "quality assurance", "automaticien"),
}  # fmt: skip


# Mots trop généraux pour suffire seuls : « Responsable informatique » est IT,
# « Chargé de recrutement IT » ou « Digital Marketing Manager » ne le sont pas.
GENERIC_IT = ("si", "it", "numerique", "digital", "informatique", "informatiques")
# Métiers non IT même avec un mot technique dans le titre (« Acheteur IT, Telecom »).
NON_IT_ROLES = (
    "recrutement", "recruteur", "recruiter", "talent acquisition", "marketing", "comptable",
    "accountant", "juriste", "legal", "acheteur", "acheteuse", "buyer",
    "ressources humaines",
)  # fmt: skip
# Métiers qui ne sont IT que si le titre contient un terme technique précis.
WEAK_NON_IT_ROLES = (
    "commercial", "commerciale", "sales", "account", "business developer", "rh", "hr",
    "communication", "formateur", "formatrice", "assistant", "assistante", "talent",
)  # fmt: skip


def _matches(text: str, words: set[str], keywords: tuple[str, ...]) -> bool:
    padded = f" {text} "
    return any((f" {kw} " in padded) if " " in kw else (kw in words) for kw in keywords)


def categorize(title: str | None) -> list[str]:
    """Familles de métiers IT correspondant au titre (liste vide : offre non IT)."""
    text = normalize_text(title)
    if not text:
        return []
    words = set(text.split())
    if _matches(text, words, NON_IT_ROLES):
        return []
    categories = [
        category for category, keywords in CATEGORIES.items() if _matches(text, words, keywords)
    ]
    if categories:
        return categories
    if _matches(text, words, GENERIC_IT) and not _matches(text, words, WEAK_NON_IT_ROLES):
        return ["gestion_projet_si"]
    return []


def is_it_job(title: str | None) -> bool:
    return bool(categorize(title))
