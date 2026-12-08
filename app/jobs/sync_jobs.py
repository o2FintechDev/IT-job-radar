"""Synchronisation des offres : collecte, filtre IT, nettoyage, contrôle qualité, déduplication.

Usage :
    python -m app.jobs.sync_jobs                     # toutes les sources de data/companies.yaml
    python -m app.jobs.sync_jobs --source scalian    # une seule source
    python -m app.jobs.sync_jobs --tag public        # les sources d'une catégorie
    python -m app.jobs.sync_jobs --source sample     # offres d'exemple
    python -m app.jobs.sync_jobs --list              # liste des sources
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Job
from app.db.repositories import DataQualityRepository, JobRepository
from app.ingestion.base import JobSource, RawJob
from app.ingestion.registry import SourceConfig, build_source, load_configs
from app.ingestion.sample_source import SampleSource
from app.processing.categorize import categorize
from app.processing.clean_jobs import normalize_job
from app.processing.deduplicate import mark_duplicate
from app.quality.checks import INVALID, check_job, quality_status

logger = logging.getLogger(__name__)

COMMIT_EVERY = 100


@dataclass
class SyncReport:
    source: str
    fetched: int = 0
    not_it: int = 0
    created: int = 0
    updated: int = 0
    duplicates: int = 0
    invalid: int = 0
    skipped_reason: str | None = None
    error: str | None = None

    def summary(self) -> str:
        if self.skipped_reason:
            return f"{self.source:<16} ignorée : {self.skipped_reason}"
        line = (
            f"{self.source:<16} {self.fetched} lues, {self.not_it} hors IT, "
            f"{self.created} créées, {self.updated} mises à jour, "
            f"{self.duplicates} doublons, {self.invalid} invalides"
        )
        return f"{line} -- ERREUR : {self.error}" if self.error else line


def store_job(session: Session, raw: RawJob, report: SyncReport, *, it_only: bool) -> None:
    """Filtre, nettoie, contrôle, déduplique et enregistre une offre."""
    fields = normalize_job(raw)
    fields["category"] = categorize(fields["title"])
    if it_only and not fields["category"]:
        report.not_it += 1
        return

    issues = check_job(fields)
    fields["quality_status"] = quality_status(issues)

    jobs = JobRepository(session)
    existed = jobs.get_by_source(raw.source, raw.source_job_id) is not None
    job = jobs.upsert(raw.source, raw.source_job_id, **fields)
    report.updated += existed
    report.created += not existed
    report.invalid += fields["quality_status"] == INVALID

    if mark_duplicate(session, job):
        report.duplicates += 1

    quality = DataQualityRepository(session)
    quality.clear(entity_type="job", entity_id=str(job.id))
    for issue in issues:
        quality.add(
            entity_type="job",
            entity_id=str(job.id),
            issue_type=issue.issue_type,
            message=issue.message,
            severity=issue.severity,
        )


def known_ids(session: Session, source: str) -> frozenset[str]:
    return frozenset(session.scalars(select(Job.source_job_id).where(Job.source == source)))


def sync_source(session: Session, source: JobSource, *, since_days: int, limit: int) -> SyncReport:
    """Synchronise une source. Une erreur annule le lot en cours sans arrêter les autres sources."""
    report = SyncReport(source=source.name)
    if not source.is_configured():
        report.skipped_reason = "identifiants absents du .env"
        return report
    try:
        for raw in source.fetch(
            since_days=since_days, limit=limit, known_ids=known_ids(session, source.name)
        ):
            report.fetched += 1
            store_job(session, raw, report, it_only=not source.prefiltered_it)
            if report.fetched % COMMIT_EVERY == 0:
                session.commit()
        session.commit()
    except Exception as exc:  # noqa: BLE001 - une source en échec ne doit pas bloquer les autres
        session.rollback()
        logger.exception("Échec de la synchronisation de %s", source.name)
        report.error = f"{type(exc).__name__}: {exc}"
    return report


def select_sources(
    configs: list[SourceConfig], *, source: str | None, tag: str | None
) -> list[JobSource]:
    if source == "sample":
        return [SampleSource()]
    selected = [
        config
        for config in configs
        if (source in (None, "all") or config.key == source) and (tag is None or tag in config.tags)
    ]
    if not selected:
        raise SystemExit(f"Aucune source ne correspond (source={source}, tag={tag}).")
    return [build_source(config) for config in selected]


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    configs = load_configs()
    parser = argparse.ArgumentParser(description="Synchronise les offres d'emploi.")
    parser.add_argument("--source", choices=["all", "sample", *(c.key for c in configs)])
    parser.add_argument("--tag", help="gros_recruteur, croissance, leader, public")
    parser.add_argument("--days", type=int, default=settings.sync_published_since_days)
    parser.add_argument("--max", type=int, default=settings.sync_max_jobs_per_source)
    parser.add_argument("--list", action="store_true", help="affiche les sources et quitte")
    args = parser.parse_args(argv)

    if args.list:
        for config in configs:
            print(f"{config.key:<16} {config.name:<28} {config.ats:<16} {', '.join(config.tags)}")
        return 0

    logging.basicConfig(level=settings.log_level, format="%(levelname)s %(name)s: %(message)s")
    # httpx journalise chaque requête au niveau INFO : trop verbeux pour une collecte.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    from app.db.session import SessionLocal

    sources = select_sources(configs, source=args.source, tag=args.tag)
    with SessionLocal() as session:
        reports = [
            sync_source(session, source, since_days=args.days, limit=args.max) for source in sources
        ]

    for report in reports:
        print(report.summary())
    return 1 if any(report.error for report in reports) else 0


if __name__ == "__main__":
    raise SystemExit(main())
