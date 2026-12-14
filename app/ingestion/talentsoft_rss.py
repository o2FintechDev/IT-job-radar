"""Flux RSS des sites carrière Talentsoft.

Utilisé pour « Choisir le service public » (État, collectivités territoriales, hôpitaux :
les offres d'emploi-territorial y sont reprises) et pour Crédit Agricole.
Chaque flux ne renvoie que ses 20 offres les plus récentes : on combine plusieurs flux
filtrés (famille « Numérique » x région) pour couvrir davantage d'offres. Les filtres d'un
même flux se cumulent (métier ET région).

Un groupe peut avoir un site par filiale, avec les mêmes références d'offres : les filiales
sont lues d'abord, pour que l'offre porte leur nom plutôt que celui du groupe.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from app.ingestion.base import JobSource, RawJob
from app.ingestion.common import is_too_old, parse_rfc822, raise_for_status
from app.ingestion.http import PoliteClient

logger = logging.getLogger(__name__)

FEED_PATH = "/handlers/offerRss.ashx?LCID=1036"
_POSTAL = re.compile(r"\b(\d{5})\s+(.+)$")
# Offres d'emploi-territorial : « O077261120000990 - Intitulé - Employeur ».
_TERRITORIAL_ID = re.compile(r"^O\d{3}\d+$")


def parse_title(raw_title: str) -> tuple[str, str, str | None]:
    """'ID - Intitulé [- Employeur]' -> (id, intitulé, employeur)."""
    job_id, _, rest = raw_title.partition(" - ")
    employer = None
    if _TERRITORIAL_ID.match(job_id.strip()) and " - " in rest:
        rest, _, employer = rest.rpartition(" - ")
    return job_id.strip(), rest.strip(), (employer or "").strip() or None


def parse_address(address: str | None) -> tuple[str | None, str | None]:
    """'3, rue Paul Cézanne : 77000 Melun' -> ('77000', 'Melun')."""
    if not address:
        return None, None
    match = _POSTAL.search(address)
    if match:
        return match.group(1), match.group(2).strip(" .")
    return None, address.strip(" .")


@dataclass(frozen=True)
class Feed:
    query: str = ""
    # Région garantie par le filtre du flux : utile quand l'offre n'indique pas de lieu.
    region: str | None = None

    @classmethod
    def parse(cls, value: str | dict[str, Any]) -> Feed:
        return cls(**value) if isinstance(value, dict) else cls(query=value)


@dataclass(frozen=True)
class Site:
    base_url: str
    company: str | None = None
    feeds: list[Feed] = field(default_factory=lambda: [Feed()])


def item_to_raw_job(
    source: str, default_company: str | None, item: ET.Element, region: str | None = None
) -> RawJob:
    raw_title = item.findtext("title") or ""
    reference = parse_qs(urlsplit(item.findtext("link") or "").query).get("offerReference", [""])[0]
    if " - " in reference and raw_title.startswith(f"{reference} - "):
        # Référence libre contenant elle-même des tirets (Arkéa).
        job_id, title, employer = reference, raw_title[len(reference) + 3 :].strip(), None
    else:
        job_id, title, employer = parse_title(raw_title)
    # Catégories : [Domaine/Métier, Nature de l'emploi, Adresse].
    categories = [c.text or "" for c in item.findall("category")]
    nature = categories[1] if len(categories) > 1 else None
    postal_code, city = parse_address(categories[2] if len(categories) > 2 else None)
    return RawJob(
        source=source,
        source_job_id=job_id,
        title=title,
        description=item.findtext("description") or "",
        company=employer or default_company,
        location=city,
        postal_code=postal_code,
        region=region,
        contract=nature,
        url=item.findtext("link"),
        published_at=parse_rfc822(item.findtext("pubDate")),
        payload={"title": item.findtext("title"), "categories": categories},
    )


class TalentsoftRssSource(JobSource):
    def __init__(
        self,
        name: str,
        base_url: str,
        feeds: list[str | dict[str, Any]],
        company_name: str | None = None,
        prefiltered_it: bool = False,
        subsidiaries: list[dict[str, Any]] | None = None,
        client: PoliteClient | None = None,
    ) -> None:
        self.name = name
        self.prefiltered_it = prefiltered_it
        self._sites = [
            Site(
                base_url=site["base_url"].rstrip("/"),
                company=site.get("name"),
                feeds=[Feed.parse(feed) for feed in site.get("feeds") or [""]],
            )
            for site in [
                *(subsidiaries or []),
                {"base_url": base_url, "name": company_name, "feeds": feeds},
            ]
        ]
        self._client = client

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        client = self._client or PoliteClient(min_interval=1.0)
        seen: set[str] = set()
        errors: list[httpx.HTTPError] = []
        try:
            for site in self._sites:
                try:
                    items = self._read_site(client, site)
                except httpx.HTTPError as exc:
                    # Le site d'une filiale en panne ne doit pas priver des autres.
                    logger.warning("%s : %s illisible (%s)", self.name, site.base_url, exc)
                    errors.append(exc)
                    continue
                for item, region in items:
                    if len(seen) >= limit:
                        return
                    raw = item_to_raw_job(self.name, site.company, item, region)
                    # Un même poste peut figurer dans plusieurs flux.
                    if raw.source_job_id in seen or is_too_old(raw.published_at, since_days):
                        continue
                    seen.add(raw.source_job_id)
                    yield raw
            if len(errors) == len(self._sites):
                raise errors[0]
        finally:
            if self._client is None:
                client.close()

    def _read_site(self, client: PoliteClient, site: Site) -> list[tuple[ET.Element, str | None]]:
        items: list[tuple[ET.Element, str | None]] = []
        for feed in site.feeds:
            url = f"{site.base_url}{FEED_PATH}" + (f"&{feed.query}" if feed.query else "")
            response = client.get(url)
            raise_for_status(response, self.name)
            items += [(item, feed.region) for item in ET.fromstring(response.content).iter("item")]
        return items
