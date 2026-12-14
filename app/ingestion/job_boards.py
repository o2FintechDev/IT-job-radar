"""Pages carrière hébergées par Ashby, Greenhouse et Lever.

Ces trois outils exposent toutes les offres d'une entreprise, description comprise, en
un seul appel. On ne garde que les offres situées en France.
"""

from __future__ import annotations

import html
from collections.abc import Callable, Iterator
from typing import Any

from app.ingestion.base import JobSource, RawJob
from app.ingestion.common import (
    from_timestamp_ms,
    is_too_old,
    parse_iso,
    raise_for_status,
    without_personal_data,
)
from app.ingestion.http import PoliteClient
from app.processing.clean_jobs import looks_french

WORKPLACE = {"remote": "full", "hybrid": "hybrid", "onsite": "on_site", "on-site": "on_site"}


def _workplace(value: str | None) -> str | None:
    return WORKPLACE.get((value or "").lower().replace("_", "").replace(" ", ""))


# --- Ashby ---------------------------------------------------------------------

ASHBY_API = "https://api.ashbyhq.com/posting-api/job-board/{board}"
ASHBY_CONTRACTS = {"Intern": "Stage", "Contract": "Freelance", "Temporary": "CDD"}


def _ashby_remote(job: dict[str, Any]) -> str | None:
    """workplaceType (Remote/Hybrid/OnSite) prime ; isRemote seul vaut télétravail complet."""
    workplace = _workplace(job.get("workplaceType"))
    if workplace:
        return workplace
    return "full" if job.get("isRemote") else None


def ashby_to_raw_job(source: str, company: str, job: dict[str, Any]) -> RawJob | None:
    address = (job.get("address") or {}).get("postalAddress") or {}
    places = [job.get("location"), address.get("addressCountry"), address.get("addressLocality")]
    places += [loc.get("location") for loc in job.get("secondaryLocations") or []]
    if not looks_french(*places):
        return None
    return RawJob(
        source=source,
        source_job_id=str(job["id"]),
        title=job.get("title") or "",
        description=job.get("descriptionHtml") or job.get("descriptionPlain") or "",
        company=company,
        location=address.get("addressLocality") or job.get("location"),
        region=address.get("addressRegion"),
        contract=ASHBY_CONTRACTS.get(job.get("employmentType") or ""),
        remote=_ashby_remote(job),
        url=job.get("jobUrl"),
        published_at=parse_iso(job.get("publishedAt")),
        payload=without_personal_data(job),
    )


# --- Greenhouse ------------------------------------------------------------------

GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"


def greenhouse_to_raw_job(source: str, company: str, job: dict[str, Any]) -> RawJob | None:
    location = (job.get("location") or {}).get("name")
    offices = [office.get("name") for office in job.get("offices") or []]
    if not looks_french(location, *offices):
        return None
    return RawJob(
        source=source,
        source_job_id=str(job["id"]),
        title=job.get("title") or "",
        # Greenhouse renvoie le HTML échappé (&lt;p&gt;...).
        description=html.unescape(job.get("content") or ""),
        company=company,
        location=location,
        url=job.get("absolute_url"),
        published_at=parse_iso(job.get("first_published") or job.get("updated_at")),
        payload=without_personal_data(job),
    )


# --- Lever -----------------------------------------------------------------------

LEVER_API = "https://api.lever.co/v0/postings/{board}"


def _lever_description(job: dict[str, Any]) -> str:
    parts = [job.get("description") or ""]
    for item in job.get("lists") or []:
        parts.append(f"<h3>{item.get('text') or ''}</h3><ul>{item.get('content') or ''}</ul>")
    parts.append(job.get("additional") or "")
    return "\n".join(parts)


def lever_to_raw_job(source: str, company: str, job: dict[str, Any]) -> RawJob | None:
    categories = job.get("categories") or {}
    places = [
        job.get("country"),
        categories.get("location"),
        *(categories.get("allLocations") or []),
    ]
    if not looks_french(*places):
        return None
    return RawJob(
        source=source,
        source_job_id=str(job["id"]),
        title=job.get("text") or "",
        description=_lever_description(job),
        company=company,
        location=categories.get("location"),
        contract=categories.get("commitment"),
        remote=_workplace(job.get("workplaceType")),
        url=job.get("hostedUrl"),
        published_at=from_timestamp_ms(job.get("createdAt")),
        payload=without_personal_data(job),
    )


# --- Source commune ----------------------------------------------------------------

BOARDS: dict[str, tuple[str, dict[str, str], str, Callable[..., RawJob | None]]] = {
    # ats: (adresse, paramètres, clé de la liste dans la réponse, conversion)
    "ashby": (ASHBY_API, {}, "jobs", ashby_to_raw_job),
    "greenhouse": (GREENHOUSE_API, {"content": "true"}, "jobs", greenhouse_to_raw_job),
    "lever": (LEVER_API, {"mode": "json"}, "", lever_to_raw_job),
}


class JobBoardSource(JobSource):
    def __init__(
        self,
        name: str,
        company_name: str,
        ats: str,
        board: str,
        client: PoliteClient | None = None,
    ) -> None:
        self.name = name
        self._company_name = company_name
        url, self._params, self._list_key, self._convert = BOARDS[ats]
        self._url = url.format(board=board)
        self._client = client

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        client = self._client or PoliteClient()
        try:
            response = client.get(self._url, params=self._params)
            raise_for_status(response, self.name)
            data = response.json()
            jobs = data[self._list_key] if self._list_key else data
        finally:
            if self._client is None:
                client.close()

        self.open_ids = {str(job["id"]) for job in jobs}
        returned = 0
        for job in jobs:
            if returned >= limit:
                return
            raw = self._convert(self.name, self._company_name, job)
            if raw is None or is_too_old(raw.published_at, since_days):
                continue
            yield raw
            returned += 1
