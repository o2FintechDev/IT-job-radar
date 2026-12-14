"""SmartRecruiters : API publique des offres (Scalian, Alten, Sopra Steria, Devoteam...).

La liste ne contient pas la description : il faut un appel par offre. Pour rester sobre,
on n'appelle le détail que pour les offres IT encore inconnues.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from app.ingestion.base import JobSource, RawJob
from app.ingestion.common import is_too_old, parse_iso, raise_for_status, without_personal_data
from app.ingestion.http import PoliteClient
from app.processing.categorize import is_it_job

API = "https://api.smartrecruiters.com/v1/companies/{company}/postings"
PAGE_SIZE = 100


def _label(value: Any) -> str | None:
    return value.get("label") if isinstance(value, dict) else None


def _description(detail: dict[str, Any]) -> str:
    sections = (detail.get("jobAd") or {}).get("sections") or {}
    parts = []
    for key in ("jobDescription", "qualifications", "additionalInformation", "companyDescription"):
        section = sections.get(key) or {}
        if section.get("text"):
            parts.append(f"<h3>{section.get('title') or ''}</h3>{section['text']}")
    return "\n".join(parts)


def _remote(location: dict[str, Any]) -> str | None:
    if location.get("remote"):
        return "full"
    if location.get("hybrid"):
        return "hybrid"
    return None


def to_raw_job(source: str, company_name: str, detail: dict[str, Any]) -> RawJob:
    location = detail.get("location") or {}
    contract = next(
        (
            field.get("valueLabel")
            for field in detail.get("customField") or []
            if "contrat" in (field.get("fieldLabel") or "").lower()
        ),
        None,
    ) or _label(detail.get("typeOfEmployment"))
    return RawJob(
        source=source,
        source_job_id=str(detail["id"]),
        title=detail.get("name") or "",
        description=_description(detail),
        company=company_name,
        location=location.get("city"),
        postal_code=location.get("postalCode"),
        contract=contract,
        experience=_label(detail.get("experienceLevel")),
        remote=_remote(location),
        url=detail.get("postingUrl"),
        published_at=parse_iso(detail.get("releasedDate")),
        payload=without_personal_data(detail),
    )


class SmartRecruitersSource(JobSource):
    def __init__(
        self, name: str, company_name: str, company_id: str, client: PoliteClient | None = None
    ) -> None:
        self.name = name
        self._company_name = company_name
        self._api = API.format(company=company_id)
        self._client = client

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        client = self._client or PoliteClient(min_interval=0.3)
        try:
            yield from self._fetch(client, since_days, limit, known_ids)
        finally:
            if self._client is None:
                client.close()

    def _fetch(
        self, client: PoliteClient, since_days: int, limit: int, known_ids: frozenset[str]
    ) -> Iterator[RawJob]:
        returned = 0
        offset = 0
        listed: set[str] = set()
        while returned < limit:
            response = client.get(
                self._api, params={"limit": PAGE_SIZE, "offset": offset, "country": "fr"}
            )
            raise_for_status(response, self.name)
            postings = response.json().get("content", [])
            listed.update(str(posting["id"]) for posting in postings)
            for posting in postings:
                if returned >= limit:
                    return
                if (
                    str(posting["id"]) in known_ids
                    or not is_it_job(posting.get("name"))
                    or is_too_old(parse_iso(posting.get("releasedDate")), since_days)
                ):
                    continue
                detail = client.get(f"{self._api}/{posting['id']}")
                if detail.status_code == 404:  # offre retirée entre-temps
                    continue
                raise_for_status(detail, self.name)
                yield to_raw_job(self.name, self._company_name, detail.json())
                returned += 1
            if len(postings) < PAGE_SIZE:
                self.open_ids = listed
                return
            offset += PAGE_SIZE
