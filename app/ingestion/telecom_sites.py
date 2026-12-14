"""Sites carrière d'opérateurs télécoms : Bouygues Telecom et SFR.

Les autres passent par les lecteurs communs (Orange : phenom, Free : smartrecruiters...).
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import urljoin

from app.ingestion.base import RawJob
from app.ingestion.career_sites import MAX_LIST_PAGES, CareerSite, Listing
from app.ingestion.common import raise_for_status
from app.ingestion.http import PoliteClient
from app.processing.categorize import is_it_job
from app.processing.clean_jobs import strip_html


def _french_date(value: str) -> datetime:
    return datetime.strptime(value, "%d/%m/%Y").replace(tzinfo=UTC)


_BT_CARD = re.compile(
    r'<div class="card-offer enlarge">.*?href="([^"]+-reference-(\d+))"', re.DOTALL
)
_BT_TITLE = re.compile(r'<h3 class="h3">(.*?)</h3>', re.DOTALL)
_BT_DATE = re.compile(r"Publié le (\d\d/\d\d/\d{4})")
_BT_TAG = re.compile(r"#(contract|salary|location)\"></use>\s*</svg>(.*?)</div>", re.DOTALL)
_BT_TEXT = re.compile(r'class="offer-summary__content">(.*?)</section>', re.DOTALL)
_BT_CITY = re.compile(r"(?:Lieu|Localisation)\s*:\s*([^\n]{2,40})$", re.MULTILINE)


class BouyguesTelecomSource(CareerSite):
    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        for page in range(1, MAX_LIST_PAGES):
            suffix = f"page/{page}/" if page > 1 else ""
            response = self._get(client, f"{self._base_url}/{suffix}")
            if response.status_code == 404:
                return
            raise_for_status(response, self.name)
            cards = list(_BT_CARD.finditer(response.text))
            for card in cards:
                title, date = _BT_TITLE.search(card.group(0)), _BT_DATE.search(card.group(0))
                if title is None:
                    continue
                name = strip_html(title.group(1))
                tags = {key: strip_html(value) for key, value in _BT_TAG.findall(card.group(0))}
                yield Listing(
                    id=card.group(2),
                    title=name,
                    url=card.group(1),
                    published_at=_french_date(date.group(1)) if date else None,
                    wanted=tags.get("location") != "International" and is_it_job(name),
                    details=tags,
                )
            if not cards:
                return

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        found = _BT_TEXT.search(page or "")
        if found is None:
            return None
        region = listing.details.get("location")
        city = _BT_CITY.search(strip_html(found.group(1)))
        return self._raw_job(
            listing,
            description=found.group(1),
            location=city.group(1).strip(" .") if city else region,
            region=region,
            contract=listing.details.get("contract"),
            salary=listing.details.get("salary"),
        )


_SFR_OFFER = re.compile(
    r'<a href="(/offer/view/(\d+))"[^>]*><h4>(.*?)</h4>.*?<ul class="liste-fleche">(.*?)</ul>',
    re.DOTALL,
)
_SFR_FIELD = re.compile(r'<li>([^<:]+?)\s*:\s*<span class="bolder">(.*?)</span>', re.DOTALL)
_SFR_TEXT = re.compile(r'<td colspan="2" class="align-left pt-3">(.*?)</table>', re.DOTALL)


class SfrSource(CareerSite):
    def listings(self, client: PoliteClient) -> Iterator[Listing]:
        seen: set[str] = set()
        for page in range(1, MAX_LIST_PAGES):
            response = self._get(client, f"{self._base_url}/offer/page/{page}")
            raise_for_status(response, self.name)
            offers = _SFR_OFFER.findall(response.text)
            # Après la dernière page, le site renvoie une page déjà lue ou vide.
            if not offers or offers[0][1] in seen:
                return
            for path, number, name, block in offers:
                seen.add(number)
                title = html.unescape(strip_html(name))
                info = {key.strip(): strip_html(value) for key, value in _SFR_FIELD.findall(block)}
                date = info.get("Date de publication")
                yield Listing(
                    id=number,
                    title=title,
                    url=urljoin(self._base_url, path),
                    published_at=_french_date(date) if date else None,
                    wanted=is_it_job(title),
                    details=info,
                )

    def read(self, client: PoliteClient, listing: Listing) -> RawJob | None:
        page = self._page(client, listing.url)
        found = _SFR_TEXT.search(page or "")
        if found is None:
            return None
        department, _, city = listing.details.get("Département / ville", "").partition(" / ")
        return self._raw_job(
            listing,
            description=found.group(1),
            location=city or department or None,
            contract=listing.details.get("Type de contrat"),
        )


TELECOM_SITES: dict[str, type[CareerSite]] = {
    "bouygues_telecom": BouyguesTelecomSource,
    "sfr": SfrSource,
}
