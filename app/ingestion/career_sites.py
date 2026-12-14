"""Sites carrière de grands groupes, lus à partir de leur liste publique d'offres.

Principe commun : lire la liste (plan du site, page de recherche ou interface publique),
garder les offres IT en France encore inconnues, puis lire la page de chacune. Le fichier
robots.txt de chaque site est respecté.

- SitemapSource        : plan du site + offres au format schema.org (Vinci, Sanofi, AXA...)
- PhenomSource         : recherche Phenom (Orange, Thales)
- AccentureSource      : plan du site français d'Accenture
- SuccessFactorsSource : recherche SAP SuccessFactors (Atos, Alstom, Idemia...)
- AvatureSource        : recherche Avature (TotalEnergies)
- TalentrySource       : recherche Talentry (SNCF)
- CapgeminiSource      : interface publique de Capgemini
- SchneiderSource      : interface publique de Schneider Electric
"""

from __future__ import annotations

import html
import json
import logging
import re
from abc import abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlsplit

import httpx

from app.config import get_settings
from app.ingestion.base import JobSource, RawJob
from app.ingestion.common import is_too_old, parse_iso, raise_for_status
from app.ingestion.http import PoliteClient
from app.ingestion.offer_page import OfferDraft, page_text, read_job_posting
from app.ingestion.robots import RobotRules
from app.processing.categorize import is_it_job
from app.processing.clean_jobs import normalize_text, region_from_city, strip_html

logger = logging.getLogger(__name__)

HTML = {"Accept": "text/html,application/xhtml+xml,application/xml"}
# Au-delà, le site est considéré en panne plutôt que l'offre retirée.
MAX_PAGE_ERRORS = 5
MAX_LIST_PAGES = 200
FRANCE = {"fr", "fra", "france"}
_POSTAL = re.compile(r"\b\d{5}\b")


@dataclass
class Listing:
    """Une ligne de la liste d'offres d'un site."""

    id: str
    title: str
    url: str
    published_at: datetime | None = None
    # Faux si la liste indique déjà que l'offre n'est pas IT, ou pas en France.
    wanted: bool = True
    details: dict[str, Any] = field(default_factory=dict)


class CareerSite(JobSource):
    # Le filtre IT est appliqué ici, avant de lire la page de chaque offre.
    prefiltered_it = True
    min_interval = 0.5
    # Vrai si la liste est triée de la plus récente à la plus ancienne.
    newest_first = False

    def __init__(
        self, name: str, company_name: str, base_url: str, client: PoliteClient | None = None
    ) -> None:
        self.name = name
        self._company = company_name
        self._base_url = base_url.rstrip("/")
        self._client = client
        self._robots: dict[str, RobotRules] = {}

    @abstractmethod
    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        """Toutes les offres publiées sur le site."""

    @abstractmethod
    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        """Détail d'une offre ; None si elle n'existe plus ou n'est pas en France."""

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        client = self._client or PoliteClient(min_interval=self.min_interval)
        try:
            yield from self._fetch(client, since_days, limit, known_ids)
        finally:
            if self._client is None:
                client.close()

    def _fetch(
        self, client: PoliteClient, since_days: int, limit: int, known_ids: frozenset[str]
    ) -> Iterator[RawJob]:
        self.open_ids, self.skipped_ids = None, set()
        seen: set[str] = set()
        returned = errors = 0
        for listing in self.listings(client):
            if self.newest_first and is_too_old(listing.published_at, since_days):
                return  # liste incomplète : open_ids reste à None
            if listing.id in seen:
                continue
            seen.add(listing.id)
            if (
                returned >= limit
                or not listing.wanted
                or listing.id in known_ids
                or is_too_old(listing.published_at, since_days)
            ):
                continue
            try:
                raw = self.read(client, listing)
            except httpx.HTTPError as exc:
                errors += 1
                logger.warning("%s : offre illisible %s (%s)", self.name, listing.url, exc)
                if errors >= MAX_PAGE_ERRORS:
                    raise
                continue
            if raw is None or is_too_old(raw.published_at, since_days):
                self.skipped_ids.add(listing.id)
                continue
            returned += 1
            yield raw
        self.open_ids = seen

    def _get(
        self, client: PoliteClient, url: str, method: str = "GET", **kwargs: Any
    ) -> httpx.Response:
        host = urlsplit(url).netloc
        if host not in self._robots:
            robots = client.get(f"https://{host}/robots.txt", headers=HTML)
            self._robots[host] = RobotRules(robots.text if robots.status_code == 200 else "")
        if not self._robots[host].allows(url, get_settings().http_user_agent):
            raise PermissionError(f"{host} n'autorise pas la lecture automatique de {url}")
        return client.request(method, url, headers=HTML, **kwargs)

    def _page(self, client: PoliteClient, url: str) -> str | None:
        """HTML d'une offre ; None si elle a été retirée."""
        response = self._get(client, url)
        if response.status_code in (404, 410):
            return None
        raise_for_status(response, self.name)
        return response.text

    def _raw_job(self, listing: Listing, **fields: Any) -> RawJob:
        values = {
            "source": self.name,
            "source_job_id": listing.id,
            "title": listing.title,
            "company": self._company,
            "url": listing.url,
            "published_at": listing.published_at,
            "payload": {"url": listing.url},
        }
        return RawJob(**{**values, **{k: v for k, v in fields.items() if v is not None}})

    def _from_posting(self, listing: Listing, posting: OfferDraft | None) -> RawJob | None:
        if posting is None or (posting.country and posting.country.lower() not in FRANCE):
            return None
        company = posting.company
        if company and (len(company) > 60 or posting.title in company):
            company = None  # champ mal rempli par le site
        if company and company.lower() == self._company.lower():
            company = self._company
        postal_code = _POSTAL.search(posting.location or "")
        published = posting.published_on
        return self._raw_job(
            listing,
            title=posting.title,
            description=posting.description,
            company=company,
            location=posting.location,
            postal_code=postal_code.group(0) if postal_code else None,
            contract=posting.contract,
            salary=posting.salary,
            published_at=datetime(*published.timetuple()[:3], 12, tzinfo=UTC)
            if published
            else None,
        )


# --- Plan du site ---------------------------------------------------------------------

_LOC = re.compile(r"<loc>\s*([^<]+?)\s*</loc>")
_FR_TITLE = re.compile(r"\b(f ?h|h ?f)\b")
# Sites Radancy : /fr/emploi/{ville}/{intitulé}/{société}/{numéro}
_RADANCY = re.compile(r"/([^/]+)/([^/]+)/\d+/(\d+)/?$")


class SitemapSource(CareerSite):
    sitemap = "/sitemap.xml"

    def __init__(
        self,
        name: str,
        company_name: str,
        base_url: str,
        include: str = "/job/",
        french_only: bool = False,
        client: PoliteClient | None = None,
    ) -> None:
        """`include` : partie d'adresse commune aux offres. `french_only` : lit
        toutes les offres IT (sinon, celles en France sont repérées à leur adresse)."""
        super().__init__(name, company_name, base_url, client)
        self._include = include
        self._french_only = french_only

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        for url in self._links(client, f"{self._base_url}{self.sitemap}"):
            if self._include in url:
                yield self._listing(url)

    def _links(self, client: PoliteClient, sitemap: str) -> Iterator[str]:
        response = self._get(client, sitemap)
        raise_for_status(response, self.name)
        links = [html.unescape(link) for link in _LOC.findall(response.text)]
        if "<sitemapindex" not in response.text:
            yield from links
            return
        for link in links:
            page = self._get(client, link)
            raise_for_status(page, self.name)
            yield from (html.unescape(url) for url in _LOC.findall(page.text))

    def _listing(self, url: str) -> Listing:
        path = unquote(urlsplit(url).path.split(self._include, 1)[1]).strip("/")
        words = normalize_text(re.sub(r"[-/]", " ", path))
        numbers = re.findall(r"\d{4,}", path)
        return Listing(
            id=numbers[-1] if _RADANCY.search(url) or path[-1:].isdigit() else path,
            title=words,
            url=url,
            wanted=is_it_job(words) and self._in_france(url, words),
        )

    def _in_france(self, url: str, words: str) -> bool:
        radancy = _RADANCY.search(url)
        city = unquote(radancy.group(1)).replace("-", " ") if radancy else words
        return (
            self._french_only or bool(_FR_TITLE.search(words)) or region_from_city(city) is not None
        )

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        raw = self._from_posting(listing, read_job_posting(page) if page else None)
        if raw is None or not raw.location:
            return None
        if radancy := _RADANCY.search(listing.url):
            # La page donne parfois une rue ou le nom d'un site à la place de la ville.
            raw.location = unquote(radancy.group(1)).replace("-", " ").title()
        if ", " in raw.title and " - " in raw.title and raw.title.endswith("France"):
            # Société Générale : « Intitulé - Métier - Ville, Région, France ».
            raw.title = " - ".join(raw.title.split(" - ")[:-2]) or raw.title
        # L'adresse peut contenir un mot du métier sans que l'intitulé soit IT.
        return raw if is_it_job(raw.title) else None


class AccentureSource(SitemapSource):
    """Le plan du site ne donne que des numéros : chaque nouvelle offre est lue une fois."""

    sitemap = "/jobpostings-sitemap.xml"

    def __init__(
        self, name: str, company_name: str, base_url: str, client: PoliteClient | None = None
    ) -> None:
        super().__init__(name, company_name, base_url, "/jobdetails?id=", client=client)

    def _listing(self, url: str) -> Listing:
        number = url.split(self._include, 1)[1].split("_")[0]
        return Listing(id=number, title="", url=url)


# --- SAP SuccessFactors ----------------------------------------------------------------

_SF_LINK = re.compile(r'<a\b[^>]*href="(/[^"]*job/[^"]+/(\d+)/?)"[^>]*>([^<]+)</a>')
_SF_TOTAL = re.compile(r"paginationLabel.*?</span>", re.DOTALL)
_SF_DATE = re.compile(r'class="jobDate[^"]*"[^>]*>\s*([^<]+?)\s*<')


def _english_date(value: str | None) -> datetime | None:
    for pattern in ("%b %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(value or "", pattern).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


class SuccessFactorsSource(CareerSite):
    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        start = 0
        for _ in range(MAX_LIST_PAGES):
            url = f"{self._base_url}/search/?q=&locationsearch=France&startrow={start}"
            response = self._get(client, url)
            raise_for_status(response, self.name)
            rows = re.findall(r'<tr class="data-row.*?</tr>', response.text, re.DOTALL)
            for row in rows:
                if not (link := _SF_LINK.search(row)):
                    continue
                title = html.unescape(link.group(3)).strip()
                published = _SF_DATE.search(row)
                yield Listing(
                    id=link.group(2),
                    title=title,
                    url=urljoin(self._base_url, html.unescape(link.group(1))),
                    published_at=_english_date(published.group(1)) if published else None,
                    wanted=is_it_job(title),
                )
            start += len(rows)
            total = _SF_TOTAL.search(response.text)
            numbers = re.findall(r"\d+", strip_html(total.group(0))) if total else []
            if not rows or not numbers or start >= int(numbers[-1]):
                return

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        return self._from_posting(listing, read_job_posting(page) if page else None)


_TILE = re.compile(r'data-url="(/job/[^"]+/(\d+)/)"(.*?)(?=data-url="/job/|\Z)', re.DOTALL)
_TILE_TITLE = re.compile(r'<a class="jobTitle-link[^>]*>(.*?)</a>', re.DOTALL)
_TILE_PAGE = re.compile(r'data-per-page="(\d+)"')
_TILE_CONTRACT = re.compile(r'propertyid="customfield\d+"[^>]*>\s*(CDI|CDD|Stage|Alternance)\b')


class SuccessFactorsTilesSource(SuccessFactorsSource):
    """Présentation en vignettes, sans date ni nombre total (Eutelsat, OVHcloud)."""

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        start = 0
        seen: set[str] = set()
        for _ in range(MAX_LIST_PAGES):
            url = f"{self._base_url}/search/?q=&locationsearch=France&startrow={start}"
            response = self._get(client, url)
            raise_for_status(response, self.name)
            tiles = [tile for tile in _TILE.findall(response.text) if tile[1] not in seen]
            for path, number, block in tiles:
                seen.add(number)
                if not (name := _TILE_TITLE.search(block)):
                    continue
                title = html.unescape(strip_html(name.group(1)))
                yield Listing(
                    id=number,
                    title=title,
                    url=urljoin(self._base_url, html.unescape(path)),
                    wanted=is_it_job(title),
                )
            size = _TILE_PAGE.search(response.text)
            # Au-delà de la dernière page, le site renvoie les offres d'autres pays.
            if size is None or len(tiles) < int(size.group(1)):
                return
            start += len(tiles)

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        if page and 'itemprop="title"' not in page:  # OVHcloud
            page = f'<meta itemprop="title" content="{html.escape(listing.title)}">{page}'
        raw = self._from_posting(listing, read_job_posting(page) if page else None)
        if raw and not raw.contract and (contract := _TILE_CONTRACT.search(page or "")):
            raw.contract = contract.group(1)
        return raw


# --- Avature (TotalEnergies) -------------------------------------------------------------

_AV_LINK = re.compile(r'<a[^>]*href="([^"]*/JobDetail/[^"]*/(\d+))"[^>]*>([^<]+)</a>')
_AV_ITEM = re.compile(r'list-item-(\w+)">([^<]*)<')
_AV_FIELD = re.compile(
    r'<dl class="article__content__view__field.*?</dl>', re.IGNORECASE | re.DOTALL
)
_AV_LABEL = re.compile(r"<dt\b.*?</dt>", re.DOTALL)
AVATURE_INFO = {
    "Pays", "Ville", "Lieu de travail", "Société employeur", "Domaine", "Type de contrat",
    "Durée du contrat", "Expérience",
}  # fmt: skip


class AvatureSource(CareerSite):
    newest_first = True

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        offset = 0
        for _ in range(MAX_LIST_PAGES):
            url = f"{self._base_url}/SearchJobs/?jobRecordsPerPage=20&jobOffset={offset}"
            response = self._get(client, url)
            raise_for_status(response, self.name)
            articles = response.text.split('class="article article--result"')[1:]
            for article in articles:
                if not (link := _AV_LINK.search(article)):
                    continue
                details = {key: html.unescape(value) for key, value in _AV_ITEM.findall(article)}
                title = html.unescape(link.group(3)).strip()
                yield Listing(
                    id=link.group(2),
                    title=title,
                    url=html.unescape(link.group(1)),
                    published_at=self._date(details.get("jobCreationDate")),
                    wanted=details.get("jobCountry") == "France" and is_it_job(title),
                    details=details,
                )
            if not articles:
                return
            offset += len(articles)

    @staticmethod
    def _date(value: str | None) -> datetime | None:
        try:
            return datetime.strptime(value or "", "%d-%m-%Y").replace(tzinfo=UTC)
        except ValueError:
            return None

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        if page is None:
            return None
        info: dict[str, str] = {}
        sections: list[str] = []
        for block in _AV_FIELD.findall(page):
            label = _AV_LABEL.search(block)
            name = strip_html(label.group(0)).strip() if label else ""
            value = strip_html(_AV_LABEL.sub("", block)).strip()
            if name in AVATURE_INFO:
                info[name] = value
            elif value:
                sections.append(f"{name}\n{value}".strip())
        return self._raw_job(
            listing,
            description="\n\n".join(sections) or page_text(page),
            company=info.get("Société employeur") or listing.details.get("jobEmployerCompany"),
            location=(info.get("Ville") or "").title() or None,
            contract=listing.details.get("employmentType"),
            experience=info.get("Expérience"),
        )


# --- Talentry (SNCF) -----------------------------------------------------------------------

_NEXT_DATA = re.compile(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)
_IT_FAMILY = re.compile(r"informatique|digital|SI & Data", re.IGNORECASE)


def _find_offer(node: Any) -> dict[str, Any] | None:
    """Offre décrite dans les données de la page."""
    if isinstance(node, dict):
        if "customTags" in node and "title" in node:
            return node
        node = list(node.values())
    if isinstance(node, list):
        return next((found for item in node if (found := _find_offer(item))), None)
    return None


class TalentrySource(CareerSite):
    """La liste ne donne que des numéros : chaque offre est lue une fois, puis retenue."""

    min_interval = 0.3
    # Identifiants des champs propres au site de la SNCF.
    CONTRACT, EXPERIENCE = "187", "191"

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        response = self._get(client, f"{self._base_url}/sitemap-jobs.xml")
        raise_for_status(response, self.name)
        for url in _LOC.findall(response.text):
            yield Listing(id=url.rstrip("/").rsplit("/", 1)[-1], title="", url=url)

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        data = _NEXT_DATA.search(page) if page else None
        offer = _find_offer(json.loads(data.group(1))) if data else None
        if offer is None:
            return None
        tags = {str(tag.get("id")): tag.get("value") for tag in offer.get("customTags") or []}
        family = " ".join(str(value) for value in (offer.get("department"), *tags.values()))
        title = offer.get("title") or ""
        if not (is_it_job(title) or _IT_FAMILY.search(family)):
            return None
        description = strip_html(offer.get("description"))
        # La date du champ « publicationDate » est celle de la création, souvent ancienne.
        shown = re.match(r"Publiée le (\d{2})/(\d{2})/(\d{4})", description)
        return self._raw_job(
            listing,
            title=title,
            description=description,
            company=offer.get("company"),
            location=offer.get("location"),
            contract=tags.get(self.CONTRACT),
            experience=tags.get(self.EXPERIENCE),
            published_at=datetime(*map(int, reversed(shown.groups())), 12, tzinfo=UTC)
            if shown
            else parse_iso(offer.get("publicationDate")),
        )


# --- Capgemini --------------------------------------------------------------------------------


class CapgeminiSource(CareerSite):
    """Interface publique annoncée par le site (/wp-json/llm/v1/jobs)."""

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        for page in range(1, MAX_LIST_PAGES + 1):
            url = f"{self._base_url}/wp-json/llm/v1/jobs?country_code=fr-fr&size=50&page={page}"
            response = self._get(client, url)
            raise_for_status(response, self.name)
            data = response.json()
            for item in data.get("items", []):
                yield Listing(
                    id=item["id"].split("-")[0],
                    title=item.get("title") or "",
                    url=item["html_url"],
                    wanted=is_it_job(item.get("title")),
                    details=item,
                )
            if page >= data.get("total_pages", 0):
                return

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        response = self._get(client, listing.details["llm_url"])
        if response.status_code in (404, 410):
            return None
        raise_for_status(response, self.name)
        data = response.json()
        return self._raw_job(
            listing,
            description=data.get("content"),
            company=data.get("brand"),
            # La liste donne toutes les villes, le détail seulement la première.
            location=listing.details.get("location") or data.get("location"),
            contract=data.get("contract_type"),
        )


# --- Phenom (Orange, Thales) ------------------------------------------------------------


class PhenomSource(CareerSite):
    """`base_url` contient la langue du site, par exemple https://orange.jobs/fr/fr."""

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        start = 0
        for _ in range(MAX_LIST_PAGES):
            query = {
                "lang": "fr_fr",
                "country": "fr",
                "pageName": "search-results",
                "ddoKey": "refineSearch",
                "siteType": "external",
                "deviceType": "desktop",
                "global": True,
                "jobs": True,
                "from": start,
                "size": 500,
                "selected_fields": {"country": ["France", "FRANCE"]},
            }
            url = urljoin(self._base_url, "/widgets")
            response = self._get(client, url, method="POST", json=query)
            raise_for_status(response, self.name)
            data = response.json()["refineSearch"]
            jobs = data["data"]["jobs"]
            for job in jobs:
                slug = re.sub(r"[^\w]+", "-", job["title"]).strip("-")
                yield Listing(
                    id=str(job["jobId"]),
                    title=job["title"],
                    url=f"{self._base_url}/job/{job['jobId']}/{quote(slug)}",
                    published_at=parse_iso(job.get("postedDate")),
                    wanted=is_it_job(job["title"]),
                    details=job,
                )
            start += len(jobs)
            if not jobs or start >= data["totalHits"]:
                return

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        raw = self._from_posting(listing, read_job_posting(page) if page else None)
        if raw and listing.details.get("contractType"):
            raw.contract = listing.details["contractType"]
        return raw


# --- Schneider Electric ----------------------------------------------------------------


class SchneiderSource(CareerSite):
    """La liste publique contient déjà le texte complet de chaque offre."""

    min_interval = 5.0  # délai demandé par le robots.txt du site

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        read = 0
        for page in range(1, MAX_LIST_PAGES):
            url = f"{self._base_url}/api/jobs?country=France&lang=fr-fr&limit=100&page={page}"
            response = self._get(client, url)
            raise_for_status(response, self.name)
            data = response.json()
            for job in (entry["data"] for entry in data["jobs"]):
                yield Listing(
                    id=str(job["slug"]),
                    title=job["title"],
                    url=f"{self._base_url}/jobs/{job['slug']}?lang={job['language']}",
                    published_at=parse_iso(job.get("create_date")),
                    wanted=job.get("country_code") == "FR"
                    and "Internal Only" not in (job.get("tags2") or [])
                    and is_it_job(job["title"]),
                    details=job,
                )
            read += len(data["jobs"])
            if not data["jobs"] or read >= data["totalCount"]:
                return

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        job = listing.details
        # Le champ « qualifications » répète parfois la fin de la description.
        parts = [job.get("description"), job.get("qualifications")]
        if parts[0] and parts[1] and parts[1] in parts[0]:
            parts.pop()
        return self._raw_job(
            listing,
            description="\n".join(part for part in parts if part),
            location=job.get("city") or job.get("location_name"),
            region=job.get("state"),
        )


CAREER_SITES: dict[str, type[CareerSite]] = {
    "sitemap": SitemapSource,
    "successfactors": SuccessFactorsSource,
    "successfactors_tiles": SuccessFactorsTilesSource,
    "avature": AvatureSource,
    "talentry": TalentrySource,
    "capgemini": CapgeminiSource,
    "phenom": PhenomSource,
    "accenture": AccentureSource,
    "schneider": SchneiderSource,
}
