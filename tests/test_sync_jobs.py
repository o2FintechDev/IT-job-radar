from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.db.models import DataQualityIssue, Job
from app.ingestion.base import JobSource, RawJob
from app.ingestion.sample_source import SampleSource
from app.jobs.sync_jobs import known_ids, sync_source


class StaticSource(JobSource):
    def __init__(self, name: str, jobs: list[RawJob], configured: bool = True) -> None:
        self.name = name
        self._jobs = jobs
        self._configured = configured

    def is_configured(self) -> bool:
        return self._configured

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        yield from self._jobs[:limit]


class FailingSource(JobSource):
    name = "broken"

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        yield RawJob(source=self.name, source_job_id="B1", title="Dev", description="x" * 60)
        raise RuntimeError("API indisponible")


def raw(source: str, job_id: str, **overrides) -> RawJob:
    fields = {
        "title": "Développeur Python (H/F)",
        "description": "Développement d'API Python avec FastAPI et PostgreSQL, équipe produit.",
        "company": "Nébula Data",
        "postal_code": "75009",
        "location": "75 - Paris",
        "contract": "CDI",
        "published_at": datetime(2026, 12, 1, tzinfo=UTC),
    }
    fields.update(overrides)
    return RawJob(source=source, source_job_id=job_id, **fields)


def test_sample_sync_creates_then_updates_without_duplicating(db_session):
    first = sync_source(db_session, SampleSource(), since_days=31, limit=100)
    second = sync_source(db_session, SampleSource(), since_days=31, limit=100)

    assert (first.fetched, first.created, first.updated) == (8, 8, 0)
    assert (second.created, second.updated) == (0, 8)
    assert db_session.scalar(select(func.count()).select_from(Job)) == 8
    assert first.invalid == 1  # S-008 n'a pas de description


def test_invalid_job_is_stored_with_quality_issues(db_session):
    sync_source(db_session, SampleSource(), since_days=31, limit=100)
    job = db_session.scalars(select(Job).where(Job.source_job_id == "S-008")).one()

    issue_types = set(
        db_session.scalars(
            select(DataQualityIssue.issue_type).where(DataQualityIssue.entity_id == str(job.id))
        )
    )

    assert job.quality_status == "invalid"
    assert {"missing_description", "missing_company"} <= issue_types


def test_resync_does_not_duplicate_quality_issues(db_session):
    def issue_count() -> int:
        return db_session.scalar(select(func.count()).select_from(DataQualityIssue))

    sync_source(db_session, SampleSource(), since_days=31, limit=100)
    after_first_sync = issue_count()
    sync_source(db_session, SampleSource(), since_days=31, limit=100)

    assert after_first_sync > 0
    assert issue_count() == after_first_sync


def test_same_offer_on_two_sources_is_marked_as_duplicate(db_session):
    sync_source(
        db_session, StaticSource("source_a", [raw("source_a", "A1")]), since_days=7, limit=10
    )
    report = sync_source(
        db_session,
        StaticSource(
            "source_b",
            [raw("source_b", "B1", title="DEVELOPPEUR PYTHON - F/H", company="Nebula Data SAS")],
        ),
        since_days=7,
        limit=10,
    )

    original = db_session.scalars(select(Job).where(Job.source == "source_a")).one()
    duplicate = db_session.scalars(select(Job).where(Job.source == "source_b")).one()

    assert report.duplicates == 1
    assert duplicate.duplicate_of_id == original.id
    assert original.duplicate_of_id is None


def test_unconfigured_source_is_skipped(db_session):
    report = sync_source(
        db_session, StaticSource("off", [], configured=False), since_days=7, limit=10
    )

    assert report.skipped_reason
    assert report.fetched == 0


def test_failing_source_reports_error_and_keeps_offers_already_read(db_session):
    report = sync_source(db_session, FailingSource(), since_days=7, limit=10)

    assert report.error == "RuntimeError: API indisponible"
    assert (
        db_session.scalar(select(func.count()).select_from(Job).where(Job.source == "broken")) == 1
    )


def test_non_it_jobs_are_filtered_unless_source_is_prefiltered(db_session):
    jobs = [raw("ent", "E1"), raw("ent", "E2", title="Chargé de recrutement (H/F)")]

    report = sync_source(db_session, StaticSource("ent", jobs), since_days=7, limit=10)
    stored = db_session.scalars(select(Job).where(Job.source == "ent")).all()

    assert (report.fetched, report.not_it, report.created) == (2, 1, 1)
    assert [job.source_job_id for job in stored] == ["E1"]
    assert stored[0].category == ["developpement"]


def test_known_ids_are_passed_to_the_source(db_session):
    received = []

    class RecordingSource(StaticSource):
        def fetch(self, *, since_days, limit, known_ids=frozenset()):
            received.append(known_ids)
            yield from super().fetch(since_days=since_days, limit=limit)

    source = RecordingSource("rec", [raw("rec", "R1")])
    sync_source(db_session, source, since_days=7, limit=10)
    sync_source(db_session, source, since_days=7, limit=10)

    assert received == [frozenset(), frozenset({"R1"})]


def open_jobs(session) -> list[str]:
    stmt = select(Job.source_job_id).where(Job.source == "ent", Job.closed_at.is_(None))
    return sorted(session.scalars(stmt))


def test_offers_removed_from_the_site_are_closed(db_session):
    source = StaticSource("ent", [raw("ent", "E1"), raw("ent", "E2")])
    sync_source(db_session, source, since_days=7, limit=10)
    source.open_ids = None  # liste partielle
    assert sync_source(db_session, source, since_days=7, limit=10).closed == 0
    source.open_ids = set()  # incident : liste vide
    assert sync_source(db_session, source, since_days=7, limit=10).closed == 0
    source.open_ids = {"E2"}
    assert sync_source(db_session, source, since_days=7, limit=10).closed == 1
    assert open_jobs(db_session) == ["E2"]


def test_skipped_offers_are_remembered(db_session):
    source = StaticSource("ent", [raw("ent", "E1")])
    source.skipped_ids = {"E9"}
    sync_source(db_session, source, since_days=7, limit=10)
    sync_source(db_session, source, since_days=7, limit=10)  # déjà retenue : sans erreur
    assert known_ids(db_session, "ent") == {"E1", "E9"}


def test_republished_offer_replaces_the_removed_one(db_session):
    source = StaticSource("ent", [raw("ent", "E1"), raw("ent", "E2"), raw("ent", "E3")])
    assert sync_source(db_session, source, since_days=7, limit=10).duplicates == 2
    source._jobs = []
    source.open_ids = {"E2", "E3"}
    sync_source(db_session, source, since_days=7, limit=10)

    jobs = {j.source_job_id: j for j in db_session.scalars(select(Job).where(Job.source == "ent"))}
    originals = [key for key in ("E2", "E3") if jobs[key].duplicate_of_id is None]
    assert len(originals) == 1
    other = jobs["E3" if originals == ["E2"] else "E2"]
    assert other.duplicate_of_id == jobs[originals[0]].id
