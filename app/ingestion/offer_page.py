"""Lecture d'une offre à partir de son lien, à la demande de l'utilisateur.

Beaucoup de sites carrière décrivent leurs offres au format standard schema.org/JobPosting
(celui que lit Google). Sinon, on renvoie le texte principal de la page, à analyser par le LLM.

Les sites qui interdisent la lecture automatisée ne sont jamais appelés : l'utilisateur colle
alors le texte de l'annonce.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from html import unescape
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx

from app.config import get_settings
from app.ingestion.common import parse_iso
from app.ingestion.robots import RobotRules
from app.processing.clean_jobs import clean_title, normalize_contract, strip_html

MANUAL_PREFIX = "ajout:"
COLLECTED_LABEL = "IT Job Radar"
# Nom de domaine (sans extension) -> nom affiché. Leurs conditions ou leur fichier
# robots.txt refusent les robots : le lien est conservé mais la page n'est pas lue.
CLOSED_SITES = {
    "linkedin": "LinkedIn",
    "lnkd": "LinkedIn",
    "indeed": "Indeed",
    "welcometothejungle": "Welcome to the Jungle",
    "hellowork": "HelloWork",
    "glassdoor": "Glassdoor",
    "cadremploi": "Cadremploi",
}
_LINKEDIN_ID = re.compile(r"(?:currentJobId=|/jobs/view/(?:[^/?#]*-)?)(\d+)")
MAX_PAGE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5


class OfferPageError(RuntimeError):
    """Lien inexploitable (message destiné à l'utilisateur)."""


class TextNeededError(OfferPageError):
    """Le site ne peut pas être lu : il faut coller le texte de l'annonce."""


@dataclass
class OfferDraft:
    """Informations proposées à l'utilisateur, qui les vérifie avant d'enregistrer."""

    url: str | None = None
    title: str = ""
    company: str | None = None
    location: str | None = None
    contract: str | None = None
    salary: str | None = None
    published_on: date | None = None
    description: str = ""
    # Pays écrit sur la page (« FR », « France »), s'il est connu.
    country: str | None = None


# --- Site d'origine ------------------------------------------------------------------


def _host(url: str | None) -> str:
    return (urlsplit(url or "").hostname or "").lower()


def closed_site(url: str | None) -> str | None:
    """Nom du site s'il refuse la lecture automatisée."""
    labels = _host(url).split(".")
    return next((name for domain, name in CLOSED_SITES.items() if domain in labels), None)


def manual_source(url: str | None) -> str:
    """Source enregistrée pour une offre ajoutée à la main : « ajout:LinkedIn »."""
    return MANUAL_PREFIX + (closed_site(url) or _host(url).removeprefix("www.") or "Autre")


def is_manual(source: str) -> bool:
    return source.startswith(MANUAL_PREFIX)


def source_label(source: str) -> str:
    """Site où l'offre a été vue ; « IT Job Radar » si l'application l'a trouvée."""
    return source.removeprefix(MANUAL_PREFIX) if is_manual(source) else COLLECTED_LABEL


def clean_url(url: str) -> str:
    """Lien sans fragment ni paramètres publicitaires (utm_...).

    Une offre LinkedIn a un seul lien, quelle que soit la page d'où il est copié."""
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ("http", "https") and "." in (parts.hostname or "")
    except ValueError:
        valid = False
    if not valid:
        raise OfferPageError("Ce lien n'est pas valide : il doit commencer par https://")
    if closed_site(url) == "LinkedIn" and (found := _LINKEDIN_ID.search(url)):
        return f"https://www.linkedin.com/jobs/view/{found.group(1)}"
    query = [(k, v) for k, v in parse_qsl(parts.query, True) if not k.lower().startswith("utm_")]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


# --- Téléchargement ------------------------------------------------------------------


def _is_public(host: str) -> bool:
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError) as exc:
        raise OfferPageError("Site introuvable : vérifie le lien.") from exc
    return all(ipaddress.ip_address(address).is_global for address in addresses)


def _robots_allow(client: httpx.Client, url: str) -> bool:
    parts = urlsplit(url)
    response = client.get(f"{parts.scheme}://{parts.netloc}/robots.txt")
    if response.status_code != 200:
        return True
    return RobotRules(response.text).allows(url, get_settings().http_user_agent)


def _check_access(client: httpx.Client, url: str, is_public: Callable[[str], bool]) -> None:
    if site := closed_site(url):
        raise TextNeededError(
            f"{site} n'autorise pas la lecture automatique : colle le texte de l'annonce, les "
            "informations seront remplies à partir de lui."
        )
    # Le lien vient d'ailleurs : il ne doit pas donner accès au réseau local.
    if urlsplit(url).scheme not in ("http", "https") or not is_public(_host(url)):
        raise OfferPageError("Ce lien ne mène pas à un site public.")
    if not _robots_allow(client, url):
        raise TextNeededError(
            "Ce site n'autorise pas la lecture automatique : colle le texte de l'annonce."
        )


def download_page(
    url: str,
    *,
    transport: httpx.BaseTransport | None = None,
    is_public: Callable[[str], bool] = _is_public,
) -> tuple[str, str]:
    """(adresse finale, HTML). Chaque redirection est contrôlée comme le lien d'origine."""
    headers = {"User-Agent": get_settings().http_user_agent, "Accept": "text/html"}
    try:
        with httpx.Client(timeout=20, headers=headers, transport=transport) as client:
            for _ in range(MAX_REDIRECTS + 1):
                _check_access(client, url, is_public)
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code in (404, 410):
                        raise OfferPageError("Cette offre n'existe plus sur le site.")
                    if response.status_code >= 400:
                        raise TextNeededError(
                            f"Le site refuse l'accès (erreur {response.status_code}) : colle le "
                            "texte de l'annonce."
                        )
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > MAX_PAGE_BYTES:
                            raise TextNeededError("Page trop lourde : colle le texte de l'annonce.")
                    return url, body.decode(response.encoding or "utf-8", errors="replace")
    except httpx.HTTPError as exc:
        raise TextNeededError("Le site ne répond pas : colle le texte de l'annonce.") from exc
    raise TextNeededError("Trop de redirections : colle le texte de l'annonce.")


# --- Analyse --------------------------------------------------------------------------

_JSON_LD = re.compile(
    r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL
)
_NOISE = re.compile(
    r"<(script|style|noscript|svg|nav|header|footer|head)\b.*?</\1\s*>|<!--.*?-->",
    re.IGNORECASE | re.DOTALL,
)
_MAIN = re.compile(r"<main\b.*?</main\s*>", re.IGNORECASE | re.DOTALL)
_SALARY_UNITS = {
    "YEAR": "par an",
    "MONTH": "par mois",
    "DAY": "par jour",
    "HOUR": "par heure",
}


def _walk(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _text(value: Any) -> str | None:
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("name") or value.get("value")
    text = " ".join(strip_html(str(value)).split()) if value else ""
    return text if text.lower() not in ("", "unavailable") else None  # Accenture


def _location(posting: dict[str, Any]) -> str | None:
    place = _first(posting.get("jobLocation"))
    address = place.get("address", place) if isinstance(place, dict) else place
    if isinstance(address, dict):
        code, city = _text(address.get("postalCode")), _text(address.get("addressLocality"))
        if code and city and code in city:
            return city
        return " ".join(p for p in (code, city) if p) or _text(address.get("addressRegion"))
    return _text(address)


def _country(posting: dict[str, Any]) -> str | None:
    place = _first(posting.get("jobLocation"))
    address = place.get("address") if isinstance(place, dict) else None
    return _text(address.get("addressCountry")) if isinstance(address, dict) else None


def _salary(posting: dict[str, Any]) -> str | None:
    found = _read_salary(_first(posting.get("baseSalary")))
    return found if found and re.search(r"\d", found) else None  # « Non renseigné »


def _read_salary(salary: Any) -> str | None:
    if not isinstance(salary, dict):
        return _text(salary)
    value = salary.get("value")
    if not isinstance(value, dict):
        return _text(value)
    bounds = [str(b) for b in (value.get("minValue"), value.get("maxValue")) if b]
    amount = " - ".join(dict.fromkeys(bounds)) or str(value.get("value") or "")
    unit = _SALARY_UNITS.get(str(value.get("unitText")).upper())
    return " ".join(p for p in (amount, salary.get("currency"), unit) if p) if amount else None


def _contract(value: Any) -> str | None:
    values = value if isinstance(value, list) else [value]
    for item in (str(v) for v in values if v):
        if item.upper() in ("INTERN", "INTERNSHIP"):
            return "Stage"
        if item.upper() in ("CONTRACTOR", "FREELANCE"):
            return "Freelance"
        if item.upper() == "VIE":
            return "VIE"
        if found := normalize_contract(item.replace("_", " ")):
            return found
    return None


def read_job_posting(html: str) -> OfferDraft | None:
    """Offre décrite au format schema.org/JobPosting, ou None."""
    for block in _JSON_LD.findall(html):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for node in _walk(data):
            if "JobPosting" not in str(node.get("@type")):
                continue
            posted = parse_iso((_text(node.get("datePosted")) or "").replace("/", "-"))
            # Certains sites écrivent « Description », ou échappent le HTML deux fois.
            description = str(node.get("description") or node.get("Description") or "")
            draft = OfferDraft(
                title=clean_title(_text(node.get("title"))),
                company=_text(node.get("hiringOrganization")),
                location=_location(node),
                contract=_contract(node.get("employmentType")),
                salary=_salary(node),
                published_on=posted.date() if posted else None,
                description=strip_html(strip_html(description)),
                country=_country(node),
            )
            if draft.title and draft.description:
                return draft
    return _read_microdata(html)


_VOID_TAGS = {"meta", "br", "img", "input", "hr", "link"}


def _property(html: str, name: str) -> str | None:
    values = (
        _element(html, m) for m in re.finditer(rf'<(\w+)\b[^>]*itemprop="{name}"[^>]*>', html)
    )
    # Un même texte peut figurer deux fois (versions ordinateur et mobile).
    return "\n".join(dict.fromkeys(value for value in values if value)) or None


def _element(html: str, start: re.Match[str]) -> str | None:
    """Valeur HTML d'une propriété : attribut « content » ou contenu de la balise."""
    if content := re.search(r'\bcontent="([^"]*)"', start.group(0)):
        return content.group(1)
    tag, depth = start.group(1), 1
    if tag in _VOID_TAGS:
        return None
    for other in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start.end() :]):
        depth += -1 if other.group(1) else 1
        if depth == 0:
            return html[start.end() : start.end() + other.start()]
    return None


def _microdata_date(value: str | None) -> date | None:
    if parsed := parse_iso(value):
        return parsed.date()
    try:
        return datetime.strptime(value or "", "%a %b %d %H:%M:%S UTC %Y").date()
    except ValueError:
        return None


def _read_microdata(html: str) -> OfferDraft | None:
    """Même vocabulaire, écrit dans les balises (SAP SuccessFactors, SmartRecruiters)."""
    if not all(f'itemprop="{name}"' in html for name in ("title", "description")):
        return None

    def text(name: str) -> str | None:
        return _text(_property(html, name))

    # SuccessFactors : « Courbevoie, FR, 92400 » ou « Coubert, Île-de-France, FR ».
    lines = [unescape(line) for line in (_property(html, "streetAddress") or "").split("\n")]
    address = [p.strip() for p in lines[0].split(",") if p.strip()]
    country = next((p for p in address if re.fullmatch(r"[A-Z]{2}", p)), None)
    if country:
        postal = next((p for p in address if re.fullmatch(r"\d{5}", p)), None)
        places = [p for p in address if p not in (country, postal)]
        location = " ".join(p for p in (postal, ", ".join(places)) if p) or None
        if len(lines) > 1:  # plusieurs villes : « PARIS, FR, 75017 » puis « LYON, FR, 69003 »
            cities = [line.split(",")[0].strip() for line in lines if f" {country}" in line]
            location = ", ".join(dict.fromkeys(cities))
    elif text("addressLocality"):
        location = " ".join(p for p in (text("postalCode"), text("addressLocality")) if p)
    else:
        location = None
        # Nouvelles pages SuccessFactors : « Lyon, France, 69004 » ou « France - Lyon ».
        if place := re.search(r">\s*([^<>]{0,60}\bFrance\b[^<>]{0,60}?)\s*</span>", html):
            parts = re.split(r",|\s-\s|\bFrance\b", unescape(place.group(1)))
            names = [p.strip() for p in parts if p.strip()]
            location = " ".join(sorted(names, key=lambda p: not p.isdigit())) or "France"
            country = "France"
    draft = OfferDraft(
        title=clean_title(text("title")),
        company=text("hiringOrganization"),
        location=location,
        contract=_contract(text("employmentType")),
        published_on=_microdata_date(text("datePosted")),
        description=strip_html(_property(html, "description") or ""),
        country=country or text("addressCountry"),
    )
    return draft if draft.title and draft.description else None


def page_text(html: str) -> str:
    """Texte principal de la page, sans menus ni pied de page."""
    main = _MAIN.search(html)
    return strip_html(_NOISE.sub(" ", main.group(0) if main else html))
