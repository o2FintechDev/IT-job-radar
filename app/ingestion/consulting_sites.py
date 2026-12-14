"""Sites de sociétés de conseil et de cabinets de recrutement.

- AstekSource       : interface publique WordPress
- TeamtailorSource  : flux RSS public Teamtailor (Smile)
- ViverisSource     : liste complète sur une seule page
- PwcSource         : liste publique, sans le texte des offres (hébergé sur un site fermé)
- SynantoSource     : liste du site, offres hébergées par jobposting.pro
- MichaelPageSource : rayon « Technology »
- LhhSource         : plan du site des offres en France
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import unquote, urljoin
from xml.etree import ElementTree as ET

from app.config import get_settings
from app.ingestion.base import RawJob
from app.ingestion.career_sites import MAX_LIST_PAGES, CareerSite, Listing, SitemapSource
from app.ingestion.common import is_too_old, parse_iso, parse_rfc822, raise_for_status
from app.ingestion.http import PoliteClient
from app.ingestion.offer_page import read_job_posting
from app.processing.categorize import is_it_job
from app.processing.clean_jobs import normalize_text, region_from_city, strip_html


class AstekSource(CareerSite):
    min_interval = 10.0  # délai demandé par le robots.txt du site

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        for page in range(1, MAX_LIST_PAGES):
            url = f"{self._base_url}/wp-json/wp/v2/job-listings?per_page=100&page={page}"
            response = self._get(client, url)
            raise_for_status(response, self.name)
            for job in response.json():
                # « Développeur Java – Lille, France (H/F) »
                full = html.unescape(job["title"]["rendered"])
                title, dash, place = full.rpartition(" – ")
                city = (job.get("meta") or {}).get("_job_location")
                french = "france" in place.lower() or region_from_city(city) is not None
                title = title if dash and "," in place else full
                yield Listing(
                    id=str(job["id"]),
                    title=title,
                    url=job["link"],
                    published_at=parse_iso(job.get("date_gmt")),
                    wanted=french and is_it_job(title),
                    # Le reste contient l'adresse e-mail du recruteur : non conservé.
                    details={
                        "text": job["content"]["rendered"],
                        "city": city,
                        "contract": " ".join(
                            name.removeprefix("job-type-")
                            for name in job.get("class_list") or []
                            if name.startswith("job-type-")
                        ),
                    },
                )
            if page >= int(response.headers.get("X-WP-TotalPages", 1)):
                return

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        info = listing.details
        return self._raw_job(
            listing, description=info["text"], location=info["city"], contract=info["contract"]
        )


class TeamtailorSource(CareerSite):
    page_size = 100

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        for page in range(MAX_LIST_PAGES):
            start = page * self.page_size
            response = self._get(client, f"{self._base_url}/jobs.rss?offset={start}")
            raise_for_status(response, self.name)
            items = list(ET.fromstring(response.content).iter("item"))
            for item in items:
                title = item.findtext("title") or ""
                # Espace de noms ignoré : seul le nom des balises compte.
                places = [
                    {child.tag.rpartition("}")[2]: child.text for child in place}
                    for place in item.iter()
                    if place.tag.rpartition("}")[2] == "location"
                ]
                french = [p for p in places if (p.get("country") or "").lower() == "france"]
                yield Listing(
                    id=item.findtext("guid") or item.findtext("link") or title,
                    title=title,
                    url=item.findtext("link") or "",
                    published_at=parse_rfc822(item.findtext("pubDate")),
                    wanted=bool(french) and is_it_job(title),
                    details={
                        "text": item.findtext("description"),
                        "remote": item.findtext("remoteStatus"),
                        "cities": [p["city"] for p in french if p.get("city")],
                        "zip": french[0].get("zip") if french else None,
                    },
                )
            if len(items) < self.page_size:
                return

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        info = listing.details
        return self._raw_job(
            listing,
            description=info["text"],
            location=", ".join(dict.fromkeys(info["cities"])) or None,
            postal_code=info["zip"],
            remote=info["remote"] if info["remote"] in ("hybrid", "full") else None,
        )


_ROW = re.compile(r"<tr data-offer=.*?>(?=\s*<td)", re.DOTALL)
_ATTRIBUTE = re.compile(r'data-([\w-]+)="([^"]*)"')
_ONCLICK = re.compile(r"location\.href='([^']+)'")
_LASTMOD = re.compile(r"<loc>([^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>")


class ViverisSource(CareerSite):
    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        sitemap = self._get(client, f"{self._base_url}/job-sitemap1.xml")
        raise_for_status(sitemap, self.name)
        # Pas de date de publication : seules les offres modifiées récemment sont gardées.
        modified = {url: parse_iso(date) for url, date in _LASTMOD.findall(sitemap.text)}
        since = get_settings().sync_published_since_days
        response = self._get(client, f"{self._base_url}/emplois/")
        raise_for_status(response, self.name)
        for row in _ROW.findall(response.text):
            info = {name: html.unescape(value) for name, value in _ATTRIBUTE.findall(row)}
            link = _ONCLICK.search(row)
            title = info.get("saisie1", "")
            url = link.group(1) if link else f"{self._base_url}/emplois/"
            yield Listing(
                id=info["offer"],
                title=title,
                url=url,
                wanted=info.get("pays", "").upper() == "FRANCE"
                and not is_too_old(modified.get(url), since)
                and is_it_job(title),
                details=info,
            )

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        info = listing.details
        texts = [value for name, value in info.items() if name.startswith("memo")]
        return self._raw_job(
            listing,
            description="\n".join(texts),
            location=info.get("listerecrut6") or info.get("region"),
            region=info.get("region"),
            contract=info.get("activite"),
        )


class PwcSource(CareerSite):
    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        for page in ("experimentes-offres", "jeunes-diplomes-offres"):
            response = self._get(client, f"{self._base_url}/{page}.html")
            raise_for_status(response, self.name)
            start = re.search(r"jsondata\s*=\s*(?=\[)", response.text)
            if start is None:
                raise ValueError(f"{self.name} : liste des offres introuvable sur {page}")
            for job in json.JSONDecoder().raw_decode(response.text[start.end() :])[0]:
                yield Listing(
                    id=job["jobreqid"],
                    title=job["title"],
                    url=job["apply"].removesuffix("/apply"),
                    published_at=parse_iso(job.get("date")),
                    wanted=job.get("iso") == "FRA" and is_it_job(job["title"]),
                    details=job,
                )

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        job = listing.details
        facts = {"Spécialité": "specialism", "Niveau": "grade", "Activité": "los"}
        lines = [f"{label} : {job[key]}." for label, key in facts.items() if job.get(key)]
        return self._raw_job(
            listing,
            description="\n".join([*lines, "Texte complet de l'offre sur le site de PwC."]),
            location=job.get("location"),
            contract=job.get("jobtype"),
        )


_SYNANTO_ITEM = re.compile(
    r'class="single-item"[^>]*data-type="([^"]*)".*?href="([^"]+)".*?<h3>(.*?)</h3>', re.DOTALL
)


class SynantoSource(CareerSite):
    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        response = self._get(
            client,
            f"{self._base_url}/wp-admin/admin-ajax.php",
            method="POST",
            data={"action": "wpc_display_xml_action"},
        )
        raise_for_status(response, self.name)
        for contract, url, name in _SYNANTO_ITEM.findall(response.text):
            title = " ".join(strip_html(name).split())
            yield Listing(
                id=url.rstrip("/").rpartition("/")[2],
                title=title,
                url=url,
                wanted=is_it_job(title),
                details={"contract": contract},
            )

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        raw = self._from_posting(listing, read_job_posting(page) if page else None)
        if raw and not raw.contract:
            raw.contract = listing.details["contract"]
        return raw


_PAGE_TILE = re.compile(
    r'about="(/job-detail/[^"]+/ref/([^"/]+))" class="job-tile.*?<h3>(.*?)</h3>'
    r'(?:(?!class="job-tile).)*?class="job-contract-type">(.*?)</div>',
    re.DOTALL,
)


def _from_past_month(reference: str, since_days: int) -> bool:
    """« jn-122026-7161171 » : offre créée en décembre 2026. Évite de lire les anciennes."""
    month = re.match(r"jn-(0[1-9]|1[0-2])(20\d\d)-", reference)
    if month is None:
        return False
    number = int(month.group(2)) * 12 + int(month.group(1))  # mois suivant, compté depuis 0
    return is_too_old(datetime(number // 12, number % 12 + 1, 1, tzinfo=UTC), since_days)


class MichaelPageSource(CareerSite):
    """Usage personnel et non commercial : voir les conditions d'utilisation du site."""

    min_interval = 1.0

    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        since = get_settings().sync_published_since_days
        for section in ("technology", "data"):
            for page in range(MAX_LIST_PAGES):
                response = self._get(client, f"{self._base_url}/jobs/{section}?page={page}")
                raise_for_status(response, self.name)
                for path, reference, name, contract in _PAGE_TILE.findall(response.text):
                    title = strip_html(name)
                    yield Listing(
                        id=reference,
                        title=title,
                        url=urljoin(self._base_url, path),
                        wanted=is_it_job(title) and not _from_past_month(reference, since),
                        details={"contract": strip_html(contract)},
                    )
                if f"page={page + 1}" not in response.text:
                    break

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        raw = self._from_posting(listing, read_job_posting(page) if page else None)
        if raw:
            raw.contract = raw.contract or listing.details["contract"]
        return raw


# Les adresses de LHH perdent les lettres accentuées : « dveloppeur », « ingnieur ».
_LOST_ACCENTS = {
    "dveloppeur": "developpeur", "ingnieur": "ingenieur", "systme": "systeme",
    "systmes": "systemes", "rseau": "reseau", "rseaux": "reseaux", "donnes": "donnees",
    "scurit": "securite", "cyberscurit": "cybersecurite", "intgrateur": "integrateur",
    "dveloppement": "developpement", "numrique": "numerique", "tlcom": "telecom",
}  # fmt: skip


class LhhSource(SitemapSource):
    sitemap = "/sitemap-jobs-france-fr.xml"

    def __init__(
        self, name: str, company_name: str, base_url: str, client: PoliteClient | None = None
    ) -> None:
        super().__init__(name, company_name, base_url, "/offres-emploi/", client=client)

    def _listing(self, url: str) -> Listing:
        slug, _, number = unquote(url.split(self._include, 1)[1]).rpartition("/")
        words = normalize_text(slug.replace("-", " ")).split()
        title = " ".join(_LOST_ACCENTS.get(word, word) for word in words)
        return Listing(id=number, title=title, url=url, wanted=is_it_job(title))


CONSULTING_SITES: dict[str, type[CareerSite]] = {
    "astek": AstekSource,
    "teamtailor": TeamtailorSource,
    "viveris": ViverisSource,
    "pwc": PwcSource,
    "synanto": SynantoSource,
    "michael_page": MichaelPageSource,
    "lhh": LhhSource,
}
