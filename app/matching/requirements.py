"""Ce qu'une annonce demande : expérience et contrat, lus dans le titre et le texte.

Les sources renseignent rarement ces champs. On ne déduit une valeur que d'une formulation
explicite ; sinon on renvoie None et l'interface signale un point à vérifier.
"""

from __future__ import annotations

import re

from app.processing.clean_jobs import (
    DEPARTMENT_TO_REGION,
    normalize_contract,
    normalize_text,
    region_from_city,
    strip_html,
)

# --- Titre ---------------------------------------------------------------------

# Marques de genre collées au mot : Ingénieur(e), Consultant.e, Développeur(rice), Testeur/euse.
_INCLUSIVE = re.compile(
    r"(?<=\w)\s?(?:\((?:e|ne|se|ve|re|euse|rice|trice|ice|ère|ière)s?\)"
    r"|[./·•\-](?:e|ne|euse|rice|trice|ère|ière)(?:[./·•\-]?s)?(?!\w))",
    re.IGNORECASE,
)
_FEMININE = {
    "ingenieure": "ingenieur",
    "developpeuse": "developpeur",
    "testeuse": "testeur",
    "consultante": "consultant",
    "chargee": "charge",
    "statisticienne": "statisticien",
    "administratrice": "administrateur",
    "technicienne": "technicien",
    "cheffe": "chef",
    "integratrice": "integrateur",
    "automaticienne": "automaticien",
    "conceptrice": "concepteur",
}


def role_text(title: str | None) -> str:
    """Intitulé comparable : sans accents ni féminin (« Consultant.e Data » -> consultant data)."""
    words = normalize_text(_INCLUSIVE.sub("", title or "")).split()
    return " ".join(_FEMININE.get(word, word) for word in words)


# --- Expérience ------------------------------------------------------------------

_WORD_NUMBERS = {
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
    "huit": 8, "dix": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
}  # fmt: skip
_NUMBER = r"(?P<n>\d{1,2}|" + "|".join(_WORD_NUMBERS) + r")"
# « 3 ans », « 3 à 5 ans », « 5+ years » : on garde la borne basse.
_DURATION = _NUMBER + r"\+? (?:(?:a|et|ou|to|or) )?(?:\d{1,2}\+? )?(?:ans?|annees?|years?)\b"
_EXPERIENCE_PATTERNS = (
    re.compile(rf"\b{_DURATION} (?:\w+ ){{0,3}}?experiences?\b"),
    re.compile(rf"\bexperiences? (?:\w+ ){{0,8}}?{_DURATION}"),
)
# L'ancienneté de l'entreprise n'est pas une exigence (« 30 ans d'expérience »).
_COMPANY_AGE = re.compile(r"\b(?:depuis|forte? de|notre experience|nos \d+)\b")
MAX_REQUIRED_YEARS = 15
_SENTENCES = re.compile(r"\n|;|\.\s+(?=[A-ZÀ-Ý•\-])")
_BEGINNER = re.compile(
    r"\b(?:debutants? (?:\w+ )?acceptee?s?|jeunes? diplomee?s?|profils? juniors?|"
    r"ouvert aux (?:juniors|debutants)|sans experience|entry level)\b"
)
_FIRST_EXPERIENCE = re.compile(r"\bpremiere (?:\w+ )?experience\b")

_JUNIOR_TITLE = re.compile(r"\b(?:junior|debutant)\b")
_SENIOR_TITLE = re.compile(
    r"\b(?:senior|lead|expert|experte|principal|staff|head|directeur|directrice|architecte|"
    r"architect|manager|responsable|sr)\b"
)
_CONFIRMED_TITLE = re.compile(r"\b(?:confirmee?|experimentee?|chef)\b")


def _years_in_text(description: str | None) -> int | None:
    for sentence in _SENTENCES.split(strip_html(description)):
        text = normalize_text(sentence)
        if "experience" not in text or _COMPANY_AGE.search(text):
            continue
        for pattern in _EXPERIENCE_PATTERNS:
            if match := pattern.search(text):
                value = match.group("n")
                years = _WORD_NUMBERS.get(value) or int(value)
                if years <= MAX_REQUIRED_YEARS:
                    return years
    return None


def required_experience(title: str | None, description: str | None) -> int | None:
    """Années d'expérience minimum demandées, ou None si l'annonce ne le dit pas."""
    heading = role_text(title)
    years = _years_in_text(description)
    if _JUNIOR_TITLE.search(heading):
        return min(years, 1) if years is not None else 0
    floor = 5 if _SENIOR_TITLE.search(heading) else 3 if _CONFIRMED_TITLE.search(heading) else None
    if floor is not None:
        return max(floor, years or 0)
    if years is not None:
        return years
    text = normalize_text(description)
    if _BEGINNER.search(text):
        return 0
    if _FIRST_EXPERIENCE.search(text):
        return 1
    return None


_CONFIRMED_EXPERIENCE = re.compile(
    r"\b(?:experience (?:\w+ )?(?:significative|confirmee|averee|solide)"
    r"|(?:solide|significative) experience|profil (?:confirme|senior|experimente)"
    r"|(?:significant|proven|strong|extensive) (?:\w+ )?experience)\b"
)


def asks_confirmed(description: str | None) -> bool:
    """« Expérience significative », « profil confirmé »... sans nombre d'années."""
    return bool(_CONFIRMED_EXPERIENCE.search(normalize_text(description)))


# --- Lieu --------------------------------------------------------------------------


def offer_region(title: str | None, location: str | None) -> str | None:
    """Région non fournie par la source : « Ecully (69) », « 69000 », « ... - Lyon »."""
    if match := re.search(r"\((97\d|2[AB]|\d{2})\)", location or ""):
        if region := DEPARTMENT_TO_REGION.get(match.group(1)):
            return region
    if match := re.fullmatch(r"\s*(97\d|\d{2})\d{2,3}\s*", location or ""):
        if region := DEPARTMENT_TO_REGION.get(match.group(1)):
            return region
    return region_from_city(location) or region_from_city(title)


# --- Contrat -----------------------------------------------------------------------

_TITLE_CONTRACTS = (
    ("Alternance", re.compile(r"\b(?:alternante?|apprentie?|apprenticeship)\b")),
    ("Stage", re.compile(r"\b(?:intern|stages)\b")),
)
_TEXT_CONTRACTS = (
    ("Stage", re.compile(r"\b(?:duree du stage|stage de \d|stage de fin d etudes?|ce stage)\b")),
    ("Alternance", re.compile(r"\b(?:contrat d (?:apprentissage|alternance)|cette alternance)\b")),
    ("CDI", re.compile(r"\b(?:cdi|contrat a duree indeterminee|permanent contract)\b")),
    ("CDD", re.compile(r"\b(?:cdd|contrat a duree determinee)\b")),
)


def offer_contract(contract: str | None, title: str | None, description: str | None) -> str | None:
    """Contrat déclaré par la source, sinon explicite dans le titre ou le texte."""
    # Volontariat international : un mot courant (« cycle de vie »), donc majuscules exigées.
    if re.search(r"\bV\.?I\.?E\b", title or ""):
        return "VIE"
    if contract:
        return contract
    if found := normalize_contract(None, title or ""):
        return found
    heading = role_text(title)
    for label, pattern in _TITLE_CONTRACTS:
        if pattern.search(heading):
            return label
    text = normalize_text(description)
    return next((label for label, pattern in _TEXT_CONTRACTS if pattern.search(text)), None)
