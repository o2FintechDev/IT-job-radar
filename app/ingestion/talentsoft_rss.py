"""Flux RSS des sites carrière Talentsoft.

Utilisé pour « Choisir le service public » (État, collectivités territoriales, hôpitaux :
les offres d'emploi-territorial y sont reprises) et pour Crédit Agricole.
Chaque flux ne renvoie que ses 20 offres les plus récentes : on combine plusieurs flux
filtrés (famille « Numérique » x région) pour couvrir davantage d'offres.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator

from app.ingestion.base import JobSource, RawJob
from app.ingestion.common import is_too_old, parse_rfc822, raise_for_status
from app.ingestion.http import PoliteClient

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


def item_to_raw_job(source: str, default_company: str | None, item: ET.Element) -> RawJob:
    job_id, title, employer = parse_title(item.findtext("title") or "")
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
        feeds: list[str],
        company_name: str | None = None,
        prefiltered_it: bool = False,
        client: PoliteClient | None = None,
    ) -> None:
        self.name = name
        self.prefiltered_it = prefiltered_it
        self._base_url = base_url.rstrip("/")
        self._feeds = feeds or [""]
        self._company_name = company_name
        self._client = client

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        client = self._client or PoliteClient(min_interval=1.0)
        seen: set[str] = set()
        try:
            for feed in self._feeds:
                url = f"{self._base_url}{FEED_PATH}" + (f"&{feed}" if feed else "")
                response = client.get(url)
                raise_for_status(response, self.name)
                for item in ET.fromstring(response.content).iter("item"):
                    if len(seen) >= limit:
                        return
                    raw = item_to_raw_job(self.name, self._company_name, item)
                    # Un même poste peut figurer dans plusieurs flux.
                    if raw.source_job_id in seen or is_too_old(raw.published_at, since_days):
                        continue
                    seen.add(raw.source_job_id)
                    yield raw
        finally:
            if self._client is None:
                client.close()
