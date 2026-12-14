"""Une certification est-elle utile pour les postes IT visés ?

Règle explicable plutôt qu'un avis du LLM : l'utilisateur voit la raison et peut
toujours corriger (le choix de l'utilisateur n'est jamais écrasé).
"""

from __future__ import annotations

from app.processing.categorize import categorize
from app.processing.clean_jobs import normalize_text
from app.profile.schema import CandidateProfile, Certification
from app.profile.skills import load_catalog, skill_key

# Organismes et certifications reconnus du secteur IT (comparés sans accents).
IT_CERTIFICATION_TERMS = (
    "aws", "amazon web services", "azure", "microsoft", "google cloud", "gcp", "cisco",
    "ccna", "ccnp", "comptia", "itil", "prince2", "pmp", "pmi", "scrum", "psm", "pspo",
    "safe", "istqb", "togaf", "cissp", "cism", "ceh", "oscp", "iso 27001", "iso27001",
    "ebios", "anssi", "secnumacademie", "kubernetes", "cka", "ckad", "cncf", "terraform",
    "hashicorp", "oracle", "red hat", "rhcsa", "rhce", "lpi", "lpic", "linux", "python",
    "pcep", "pcap", "java", "databricks", "snowflake", "tableau", "power bi", "pl 300",
    "dp 900", "dp 203", "az 900", "az 104", "ms 900", "salesforce", "servicenow", "sap",
    "vmware", "vcp", "fortinet", "nse", "palo alto", "isc2", "pix", "google data analytics",
    "tosa", "opquast", "mongodb", "docker", "gitlab", "github", "jira", "atlassian",
)  # fmt: skip
# Certifications de langue : utiles dans l'IT (documentation, équipes internationales).
LANGUAGE_CERTIFICATION_TERMS = ("toeic", "toefl", "ielts", "cambridge", "linguaskill", "bulats")


def _contains(text: str, terms: tuple[str, ...]) -> str | None:
    padded = f" {text} "
    return next((term for term in terms if f" {term} " in padded), None)


def assess_certification(
    certification: Certification, profile: CandidateProfile
) -> tuple[bool, str]:
    """(utile ?, raison lisible)."""
    text = normalize_text(f"{certification.name or ''} {certification.issuer or ''}")
    if not text:
        return False, "Certification sans nom."

    term = _contains(text, IT_CERTIFICATION_TERMS)
    if term:
        return True, f"Certification reconnue dans l'informatique ({term})."
    term = _contains(text, LANGUAGE_CERTIFICATION_TERMS)
    if term:
        return True, "Certification de langue, appréciée pour les postes IT."
    if categorize(certification.name):
        return True, "Intitulé lié à un métier de l'informatique."

    catalog = load_catalog()
    skills = catalog.find_in_text(f"{certification.name} {certification.issuer or ''}")
    if skills:
        return True, f"Porte sur une compétence technique : {', '.join(skills)}."

    targets = " ".join(profile.job_search.target_roles + [profile.headline.current_title or ""])
    target_words = set(normalize_text(targets).split()) - {"de", "des", "du", "et", "en", "la"}
    shared = target_words & set(text.split())
    if any(len(word) > 3 for word in shared):
        return True, "En lien avec les postes visés."
    return False, (
        "Sans lien avec l'informatique ni avec les postes visés : conservée dans le profil, "
        "mais pas mise en avant dans les CV adaptés."
    )


def refresh_relevance(profile: CandidateProfile) -> CandidateProfile:
    """Recalcule la pertinence des certifications, sauf celles réglées par l'utilisateur."""
    for certification in profile.certifications:
        if certification.relevance_set_by_user:
            continue
        certification.relevant, certification.relevance_reason = assess_certification(
            certification, profile
        )
    return profile


def is_same_skill(a: str, b: str) -> bool:
    catalog = load_catalog()
    return skill_key(catalog.canonical(a)) == skill_key(catalog.canonical(b))
