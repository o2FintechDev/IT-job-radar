"""Nettoyage et normalisation des offres, identiques pour toutes les sources."""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.ingestion.base import RawJob

# --- Texte -------------------------------------------------------------------

_BLOCK_TAGS = re.compile(r"<\s*(br|/p|/li|/div|/h\d)\s*/?\s*>", re.IGNORECASE)
_LIST_ITEM = re.compile(r"<\s*li[^>]*>", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t ]+")


def strip_html(text: str | None) -> str:
    """Retire les balises HTML en conservant les retours à la ligne utiles."""
    if not text:
        return ""
    text = _BLOCK_TAGS.sub("\n", text)
    text = _LIST_ITEM.sub("\n- ", text)
    text = html.unescape(_TAGS.sub(" ", text))
    lines = (_SPACES.sub(" ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def normalize_text(text: str | None) -> str:
    """Minuscules, sans accents ni ponctuation : sert aux comparaisons."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9+#]+", " ", text).split())


# Variantes longues (F/H/X) d'abord, sinon "F/H" serait retiré seul en laissant "/X".
_GENDER_MARKERS = re.compile(
    r"[\(\[]?\s*\b([hfm]\s*/\s*[hfm](\s*/\s*(?:x|nb|n|d|m|f|h))?)\b\s*[\)\]]?",
    re.IGNORECASE,
)


def clean_title(title: str | None) -> str:
    """Titre lisible : sans HTML ni mention (H/F), (F/H)..."""
    title = _GENDER_MARKERS.sub(" ", strip_html(title))
    title = re.sub(r"\s*[-–|]\s*$", "", " ".join(title.split()))
    return title.strip(" -–|")


def normalize_title(title: str | None) -> str:
    return normalize_text(clean_title(title))


_LEGAL_SUFFIXES = {"sa", "sas", "sasu", "sarl", "eurl", "se", "sca", "snc", "inc", "ltd", "gmbh"}


def normalize_company(company: str | None) -> str:
    words = [w for w in normalize_text(company).split() if w not in _LEGAL_SUFFIXES]
    return " ".join(words)


# --- Contrat, expérience, télétravail ----------------------------------------

CONTRACT_RULES: list[tuple[str, tuple[str, ...]]] = [
    # Avant CDD : « ouvert aux titulaires et aux contractuels » relève de la fonction publique.
    ("Fonction publique", ("titulaire", "titulaires", "fonctionnaire", "fonctionnaires")),
    ("Alternance", ("alternance", "apprentissage", "apprenti", "professionnalisation")),
    ("Stage", ("stage", "stagiaire", "internship")),
    ("Freelance", ("freelance", "free lance", "independant", "portage", "mission freelance")),
    ("Intérim", ("interim", "interimaire", "travail temporaire")),
    ("CDD", ("cdd", "duree determinee", "contractuel")),
    ("CDI", ("cdi", "duree indeterminee", "permanent")),
]


def normalize_contract(contract: str | None, title: str = "") -> str | None:
    """Ramène le contrat à : CDI, CDD, Freelance, Stage, Alternance, Intérim."""
    for text in (normalize_text(contract), normalize_text(title)):
        if not text:
            continue
        words = set(text.split())
        for label, keywords in CONTRACT_RULES:
            for keyword in keywords:
                if (" " in keyword and keyword in text) or keyword in words:
                    return label
    return None


# « 2 à 5 ans » : le minimum compte.
_YEARS = re.compile(r"(\d+)(?:\s*(?:a|et|ou)?\s+\d+)?\s*(?:an|ans|annee|annees)\b")
_MONTHS = re.compile(r"(\d+)\s*mois\b")


def parse_experience(experience: str | None) -> int | None:
    """Années d'expérience demandées : "Expérience exigée de 3 An(s)" -> 3."""
    text = normalize_text(experience)
    if not text:
        return None
    if any(word in text for word in ("debutant", "sans experience", "moins de", "jeune diplome")):
        return 0
    if match := _YEARS.search(text):
        return int(match.group(1))
    if match := _MONTHS.search(text):
        return int(match.group(1)) // 12
    return None


_FULL_REMOTE = (
    "full remote",
    "100 teletravail",
    "100 remote",
    "teletravail complet",
    "teletravail total",
    "totalement en teletravail",
    "entierement a distance",
)
_ON_SITE = (
    "pas de teletravail",
    "100 presentiel",
    "teletravail non possible",
    "poste sur site",
    "100 sur site",
)
_HYBRID = ("teletravail", "hybride", "remote", "jours sur site", "jours de teletravail")


def detect_remote(*texts: str | None) -> str | None:
    """'full', 'hybrid', 'on_site' ou None (non précisé)."""
    text = " ".join(normalize_text(t) for t in texts if t)
    if any(p in text for p in _FULL_REMOTE):
        return "full"
    if any(p in text for p in _ON_SITE):
        return "on_site"
    if any(p in text for p in _HYBRID):
        return "hybrid"
    return None


# --- Localisation -------------------------------------------------------------

REGION_DEPARTMENTS: dict[str, tuple[str, ...]] = {
    "Auvergne-Rhône-Alpes": (
        "01", "03", "07", "15", "26", "38", "42", "43", "63", "69", "73", "74",
    ),
    "Bourgogne-Franche-Comté": ("21", "25", "39", "58", "70", "71", "89", "90"),
    "Bretagne": ("22", "29", "35", "56"),
    "Centre-Val de Loire": ("18", "28", "36", "37", "41", "45"),
    "Corse": ("2A", "2B"),
    "Grand Est": ("08", "10", "51", "52", "54", "55", "57", "67", "68", "88"),
    "Hauts-de-France": ("02", "59", "60", "62", "80"),
    "Île-de-France": ("75", "77", "78", "91", "92", "93", "94", "95"),
    "Normandie": ("14", "27", "50", "61", "76"),
    "Nouvelle-Aquitaine": (
        "16", "17", "19", "23", "24", "33", "40", "47", "64", "79", "86", "87",
    ),
    "Occitanie": (
        "09", "11", "12", "30", "31", "32", "34", "46", "48", "65", "66", "81", "82",
    ),
    "Pays de la Loire": ("44", "49", "53", "72", "85"),
    "Provence-Alpes-Côte d'Azur": ("04", "05", "06", "13", "83", "84"),
    "Guadeloupe": ("971",),
    "Martinique": ("972",),
    "Guyane": ("973",),
    "La Réunion": ("974",),
    "Mayotte": ("976",),
}  # fmt: skip

DEPARTMENT_TO_REGION = {d: r for r, depts in REGION_DEPARTMENTS.items() for d in depts}
_REGION_BY_NORMALIZED_NAME = {normalize_text(r): r for r in REGION_DEPARTMENTS}

_LOCATION_DEPARTMENT = re.compile(r"^\s*(97\d|2[AB]|\d{2})\s*-", re.IGNORECASE)


def department_from(postal_code: str | None, location: str | None) -> str | None:
    """Département à partir du code postal, sinon du libellé "75 - Paris"."""
    code = (postal_code or "").strip()
    if re.fullmatch(r"\d{5}", code):
        if code.startswith("97"):
            return code[:3]
        if code.startswith("20"):
            return "2A" if code[:3] in ("200", "201") else "2B"
        return code[:2]
    if location and (match := _LOCATION_DEPARTMENT.match(location)):
        return match.group(1).upper()
    return None


_REGION_BY_NORMALIZED_NAME.update(
    {
        "idf": "Île-de-France",
        "rhone alpes": "Auvergne-Rhône-Alpes",
        "auvergne": "Auvergne-Rhône-Alpes",
        "paca": "Provence-Alpes-Côte d'Azur",
        "aquitaine": "Nouvelle-Aquitaine",
        "midi pyrenees": "Occitanie",
        "languedoc roussillon": "Occitanie",
        "nord pas de calais": "Hauts-de-France",
        "picardie": "Hauts-de-France",
        "alsace": "Grand Est",
        "lorraine": "Grand Est",
        "haute normandie": "Normandie",
        "basse normandie": "Normandie",
        "centre": "Centre-Val de Loire",
        "reunion": "La Réunion",
    }
)

CITIES_PATH = Path(__file__).resolve().parents[2] / "data" / "cities.csv"


def _expand(match: re.Match[str]) -> str:
    """« St Denis 93 Cedex » -> « saint denis »."""
    return {"st": "saint", "ste": "sainte"}.get(match.group(0), "")


# Grandes villes : région quand seule la ville est connue (« Paris, France »).
CITY_REGIONS: dict[str, str] = {
    "paris": "Île-de-France", "la defense": "Île-de-France", "boulogne billancourt":
    "Île-de-France", "issy les moulineaux": "Île-de-France", "neuilly sur seine":
    "Île-de-France", "courbevoie": "Île-de-France", "puteaux": "Île-de-France",
    "saint denis": "Île-de-France", "nanterre": "Île-de-France", "massy": "Île-de-France",
    "velizy": "Île-de-France", "guyancourt": "Île-de-France", "saclay": "Île-de-France",
    "montrouge": "Île-de-France", "villejuif": "Île-de-France", "saint quentin en yvelines":
    "Île-de-France", "valence": "Auvergne-Rhône-Alpes",
    "lyon": "Auvergne-Rhône-Alpes", "grenoble": "Auvergne-Rhône-Alpes",
    "clermont ferrand": "Auvergne-Rhône-Alpes", "annecy": "Auvergne-Rhône-Alpes",
    "marseille": "Provence-Alpes-Côte d'Azur", "nice": "Provence-Alpes-Côte d'Azur",
    "aix en provence": "Provence-Alpes-Côte d'Azur", "sophia antipolis":
    "Provence-Alpes-Côte d'Azur", "toulon": "Provence-Alpes-Côte d'Azur",
    "toulouse": "Occitanie", "montpellier": "Occitanie", "nantes": "Pays de la Loire",
    "angers": "Pays de la Loire", "le mans": "Pays de la Loire", "bordeaux":
    "Nouvelle-Aquitaine", "pau": "Nouvelle-Aquitaine", "niort": "Nouvelle-Aquitaine",
    "lille": "Hauts-de-France", "amiens": "Hauts-de-France", "rennes": "Bretagne",
    "brest": "Bretagne", "strasbourg": "Grand Est", "nancy": "Grand Est", "metz": "Grand Est",
    "reims": "Grand Est", "rouen": "Normandie", "caen": "Normandie", "dijon":
    "Bourgogne-Franche-Comté", "besancon": "Bourgogne-Franche-Comté", "tours":
    "Centre-Val de Loire", "orleans": "Centre-Val de Loire",
}  # fmt: skip


def normalize_region(region: str | None) -> str | None:
    """Région française officielle si reconnue ("Ile de France" -> "Île-de-France")."""
    if not region:
        return None
    return _REGION_BY_NORMALIZED_NAME.get(normalize_text(region))


@lru_cache
def _all_cities() -> dict[str, str]:
    lines = CITIES_PATH.read_text(encoding="utf-8").splitlines()
    return dict(line.split(";") for line in lines if not line.startswith("#"))


def region_from_city(location: str | None) -> str | None:
    """Grande ville citée dans le texte, sinon lieu réduit au nom d'une commune."""
    padded = f" {normalize_text(location)} "
    for city, region in CITY_REGIONS.items():
        if f" {city} " in padded:
            return region
    for part in re.split(r"[,;()|]|\s-\s", location or ""):
        name = re.sub(r"\b(\d+|cedex|st|ste)\b", _expand, normalize_text(part))
        if region := _all_cities().get(" ".join(name.split())):
            return region
    return None


def clean_location(location: str | None) -> str | None:
    """'75 - Paris 9e Arrondissement' -> 'Paris 9e Arrondissement'."""
    if not location:
        return None
    return _LOCATION_DEPARTMENT.sub("", location).strip() or None


_FRENCH_PLACES = (
    "france", "paris", "lyon", "marseille", "toulouse", "nantes", "bordeaux", "lille",
    "rennes", "nice", "montpellier", "strasbourg", "grenoble", "sophia antipolis",
    "ile de france", "la defense", "aix en provence", "brest", "toulon", "clermont ferrand",
)  # fmt: skip


def looks_french(*places: str | None) -> bool:
    """Vrai si l'un des lieux désigne la France (pays, région ou grande ville)."""
    padded = " " + " ".join(normalize_text(p) for p in places if p) + " "
    return padded.strip() in ("fr", "fra") or any(f" {p} " in padded for p in _FRENCH_PLACES)


# --- Assemblage ---------------------------------------------------------------


def fingerprint(title_normalized: str, company: str | None, region: str | None) -> str | None:
    """Empreinte d'une offre pour repérer la même annonce publiée sur plusieurs sources.

    Sans entreprise, l'empreinte serait trop peu discriminante : aucune n'est calculée.
    """
    company_normalized = normalize_company(company)
    if not title_normalized or not company_normalized:
        return None
    key = "|".join((title_normalized, company_normalized, normalize_text(region)))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def normalize_job(raw: RawJob) -> dict[str, Any]:
    """Champs du modèle Job (hors source/source_job_id) à partir d'une offre brute."""
    title = clean_title(raw.title)
    title_normalized = normalize_text(title)
    description = strip_html(raw.description)
    company = " ".join(raw.company.split()) if raw.company else None
    department = department_from(raw.postal_code, raw.location)
    region = (
        normalize_region(raw.region)
        or DEPARTMENT_TO_REGION.get(department or "")
        or region_from_city(raw.location)
    )

    return {
        "title": title,
        "title_normalized": title_normalized,
        "company": company or None,
        "location": clean_location(raw.location),
        "region": region,
        "remote": raw.remote or detect_remote(title, description),
        "contract_type": normalize_contract(raw.contract, title),
        "published_at": raw.published_at,
        "description": description,
        "salary": raw.salary.strip() if raw.salary else None,
        "experience_required": parse_experience(raw.experience),
        "url": raw.url,
        "fingerprint": fingerprint(title_normalized, company, region),
        "raw_payload": raw.payload,
    }
