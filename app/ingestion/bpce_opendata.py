"""Groupe BPCE : offres publiées en open data (Licence Ouverte Etalab).

Jeu de données « Groupe BPCE - Offres emploi publiques » sur data.gouv.fr, servi par
l'API Opendatasoft. On ne garde que les filières « Informatique » et « Digital ».
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from app.ingestion.base import JobSource, RawJob
from app.ingestion.common import is_too_old, raise_for_status, without_personal_data
from app.ingestion.http import PoliteClient

API = (
    "https://bpce.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
    "groupe-bpce-offres-emploi/records"
)
IT_INDUSTRIES = (
    "Informatique",
    "Digital",
    "Numerique",
    "Data",
    "Cybersécurité",
    "Systèmes d'information",
)
PAGE_SIZE = 100


def parse_date(value: str | None) -> datetime | None:
    """'07/12/2026 4:45:57 PM' (jour/mois/année)."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d/%m/%Y %I:%M:%S %p").replace(tzinfo=UTC)
    except ValueError:
        return None


def _text(value: Any) -> str | None:
    """L'API renvoie parfois des nombres (code postal 14000)."""
    return None if value is None else str(value)


def _salary(record: dict[str, Any]) -> str | None:
    low, high = record.get("salary_min"), record.get("salary_max")
    if low and high:
        return f"{low} - {high} EUR"
    return str(low or high) if (low or high) else None


def to_raw_job(source: str, records: list[dict[str, Any]]) -> RawJob:
    """Une offre peut être publiée sur plusieurs sites : une ligne par ville, même référence.

    On en fait une seule offre : la première ligne sert de base, toutes les villes sont listées.
    """
    record = records[0]
    cities = list(dict.fromkeys(r["city"].strip() for r in records if r.get("city")))
    location = record.get("city")
    if len(cities) > 1:
        location = f"{cities[0]} (+{len(cities) - 1} autres sites : {', '.join(cities[1:])})"
    payload = without_personal_data(record)
    payload["cities"] = cities
    return RawJob(
        source=source,
        source_job_id=str(record["referencenumber"]),
        title=record.get("title") or "",
        description=record.get("description") or "",
        # « Caisse d'Epargne Normandie », « Natixis »... plutôt que « Groupe BPCE ».
        company=record.get("organization") or record.get("company") or "Groupe BPCE",
        location=location,
        postal_code=_text(record.get("zipcode")),
        region=record.get("state"),
        contract=record.get("jobtype"),
        salary=_salary(record),
        url=record.get("url"),
        published_at=parse_date(record.get("lastmodifieddate")),
        payload=payload,
    )


class BpceOpenDataSource(JobSource):
    prefiltered_it = True

    def __init__(self, name: str = "bpce", client: PoliteClient | None = None) -> None:
        self.name = name
        self._client = client

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        # Toutes les pages d'abord (quelques centaines de lignes) pour regrouper les villes.
        by_reference: dict[str, list[dict[str, Any]]] = {}
        for record in self._records():
            # Le groupe publie aussi des postes à l'étranger.
            if record.get("country") in (None, "France") and record.get("referencenumber"):
                by_reference.setdefault(str(record["referencenumber"]), []).append(record)

        # Le site répond « OK » même pour une offre retirée : seule cette liste fait foi.
        self.open_ids = set(by_reference)
        returned = 0
        for records in by_reference.values():
            if returned >= limit:
                return
            raw = to_raw_job(self.name, records)
            if is_too_old(raw.published_at, since_days):
                continue
            yield raw
            returned += 1

    def _records(self) -> Iterator[dict[str, Any]]:
        client = self._client or PoliteClient(min_interval=0.5)
        industries = ", ".join(f'"{industry}"' for industry in IT_INDUSTRIES)
        offset = 0
        try:
            while True:
                response = client.get(
                    API,
                    params={
                        "where": f"jobindustry in ({industries})",
                        "limit": PAGE_SIZE,
                        "offset": offset,
                    },
                )
                raise_for_status(response, self.name)
                records = response.json().get("results", [])
                yield from records
                if len(records) < PAGE_SIZE:
                    return
                offset += PAGE_SIZE
        finally:
            if self._client is None:
                client.close()
