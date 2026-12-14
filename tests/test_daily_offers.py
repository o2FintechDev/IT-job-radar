"""Sélection quotidienne et API des offres du jour."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from app.api.routes_matching import get_runner
from app.db.models import Job
from app.jobs import daily_offers
from app.jobs.daily_offers import DailyRunner, NoProfileError, RunStatus, run_daily
from app.jobs.sync_jobs import SyncReport
from app.main import app
from app.matching import selection
from app.matching.selection import link_is_closed, select_daily
from app.profile.schema import CandidateProfile, JobSearch, Skill
from app.profile.service import ProfileStore
from tests.factories import job_data

TODAY = date(2026, 12, 14)


@pytest.fixture
def profile():
    return CandidateProfile(
        hard_skills=[Skill(name="Python", level="Avancé"), Skill(name="SQL", level="Avancé")],
        job_search=JobSearch(target_roles=["Data Engineer"], locations=["Ile-de-France"]),
    )


@pytest.fixture
def candidate_id(db_session, profile):
    return ProfileStore(db_session).save(profile).id


def add_job(session, number, **fields):
    data = job_data(
        source="test",
        source_job_id=str(number),
        title=f"Data Engineer {number}",
        company=f"Entreprise {number}",
        region="Île-de-France",
        contract_type="CDI",
        category=["data_ia"],
        description="Python et SQL. Débutants acceptés.",
        published_at=datetime.now(UTC),
        url=f"https://example.org/{number}",
    )
    job = Job(**{**data, **fields})
    session.add(job)
    session.flush()
    return job


def choose(session, profile, candidate_id, day=TODAY, closed=()):
    return select_daily(
        session, profile, candidate_id, today=day, is_closed=lambda url: url in closed
    )


def test_five_offers_then_others_the_next_day(db_session, profile, candidate_id):
    for number in range(7):
        add_job(db_session, number)
    first = choose(db_session, profile, candidate_id)
    again = choose(db_session, profile, candidate_id)
    tomorrow = choose(db_session, profile, candidate_id, TODAY + timedelta(days=1))
    assert [m.rank for m in first] == [1, 2, 3, 4, 5]
    assert [m.id for m in again] == [m.id for m in first]
    assert len(tomorrow) == 2
    assert not {m.job_id for m in first} & {m.job_id for m in tomorrow}


def test_selection_is_completed_later_the_same_day(db_session, profile, candidate_id):
    add_job(db_session, 1)
    assert len(choose(db_session, profile, candidate_id)) == 1
    add_job(db_session, 2)
    assert [m.rank for m in choose(db_session, profile, candidate_id)] == [1, 2]


def test_at_most_two_offers_per_company(db_session, profile, candidate_id):
    for number in range(4):
        add_job(db_session, number, company="Grosse ESN")
    assert len(choose(db_session, profile, candidate_id)) == 2
    assert len(choose(db_session, profile, candidate_id)) == 2


def test_weak_old_sample_and_duplicate_offers_are_left_out(db_session, profile, candidate_id):
    original = add_job(db_session, 1)
    add_job(db_session, 2, duplicate_of_id=original.id)
    add_job(db_session, 3, published_at=datetime.now(UTC) - timedelta(days=60))
    add_job(db_session, 4, source="sample")
    add_job(db_session, 5, quality_status="invalid")
    add_job(
        db_session,
        6,
        title="Développeur Data Center",
        description="Java, Spring, Angular, Kubernetes, Terraform et Oracle.",
    )
    # Même intitulé, même entreprise : republication.
    add_job(db_session, 7, title=original.title, company=original.company)
    offers = choose(db_session, profile, candidate_id)
    assert [m.job.title for m in offers] == [original.title]


def test_closed_offers_are_skipped_and_remembered(db_session, profile, candidate_id):
    closed = add_job(db_session, 1)
    opened = add_job(db_session, 2)
    offers = choose(db_session, profile, candidate_id, closed={closed.url})
    assert [m.job_id for m in offers] == [opened.id]
    assert closed.closed_at is not None


@pytest.mark.parametrize(
    ("status", "final_url", "expected"),
    [
        (200, "https://example.org/1", False),
        (404, "https://example.org/1", True),
        (400, "https://example.org/1", True),
        (503, "https://example.org/1", False),
        (200, "https://job-boards.greenhouse.io/acme?error=true", True),
        (200, "https://choisirleservicepublic.gouv.fr/offre-depubliee/", True),
        (200, "https://offres-emploi.lcl.com/accueil.aspx?LCID=1036", True),
    ],
)
def test_link_is_closed(monkeypatch, status, final_url, expected):
    response = httpx.Response(status, request=httpx.Request("GET", final_url))
    monkeypatch.setattr(selection.httpx, "get", lambda *a, **k: response)
    assert link_is_closed("https://example.org/1") is expected


def test_unreachable_link_is_not_considered_closed(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("hors ligne")

    monkeypatch.setattr(selection.httpx, "get", fail)
    assert link_is_closed("https://example.org/1") is False


def test_run_collects_then_selects(db_session, candidate_id, monkeypatch):
    def fake_sync(session):
        add_job(session, 1)
        return [SyncReport("a", created=3, duplicates=1), SyncReport("b", error="panne")]

    monkeypatch.setattr(daily_offers, "sync_all", fake_sync)
    monkeypatch.setattr(
        daily_offers,
        "select_daily",
        lambda *args: select_daily(*args, is_closed=lambda url: False),
    )
    status = RunStatus()
    assert len(run_daily(db_session, status=status)) == 1
    assert status.new_jobs == 2
    assert status.failed_sources == ["b"]


def test_run_without_profile(db_session):
    with pytest.raises(NoProfileError):
        run_daily(db_session)


def test_runner_reports_errors_and_stops():
    def broken_session():
        raise RuntimeError("base arrêtée")

    status = RunStatus(running=True)
    DailyRunner._run(broken_session, True, status)
    assert status.running is False
    assert status.error


# --- API ---------------------------------------------------------------------------


class FakeRunner(DailyRunner):
    def start(self, session_factory, *, sync=True):
        if self.status.running:
            return False
        self.status = RunStatus(running=True, step="Démarrage")
        return True


@pytest.fixture
def fake_runner(db_client):
    fake = FakeRunner()
    app.dependency_overrides[get_runner] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_runner, None)


def test_offers_are_empty_without_profile(db_client, fake_runner):
    body = db_client.get("/offers").json()
    assert body["offers"] == []
    assert db_client.post("/offers/run").status_code == 404


def test_only_one_run_at_a_time(db_client, fake_runner, candidate_id):
    assert db_client.post("/offers/run").status_code == 202
    assert db_client.post("/offers/run").status_code == 409
    assert db_client.get("/offers").json()["run"]["running"] is True


def test_offers_and_decisions(db_client, db_session, fake_runner, profile, candidate_id):
    add_job(db_session, 1)
    add_job(db_session, 2)
    yesterday = selection.today_in_paris() - timedelta(days=1)
    choose(db_session, profile, candidate_id, yesterday)
    add_job(db_session, 3)
    choose(db_session, profile, candidate_id, selection.today_in_paris())

    body = db_client.get("/offers").json()
    assert len(body["offers"]) == 1
    assert len(body["history"]) == 2
    offer = body["offers"][0]
    assert sum(part["maximum"] for part in offer["parts"]) == 100

    url = f"/offers/{offer['id']}"
    rejected = db_client.put(url, json={"status": "rejected", "reason": "Lieu"}).json()
    assert (rejected["status"], rejected["rejection_reason"]) == ("rejected", "Lieu")
    applied = db_client.put(url, json={"status": "applied", "reason": "Lieu"}).json()
    assert (applied["status"], applied["rejection_reason"]) == ("applied", None)
    assert db_client.put(url, json={"status": "autre"}).status_code == 422
    missing = "/offers/00000000-0000-0000-0000-000000000000"
    assert db_client.put(missing, json={"status": "new"}).status_code == 404


def test_wrong_link_is_replaced_and_never_proposed_again(
    db_client, db_session, fake_runner, profile, candidate_id, monkeypatch
):
    monkeypatch.setattr(
        select_daily, "__kwdefaults__", {"today": None, "is_closed": lambda _: False}
    )
    for number in range(6):
        add_job(db_session, number)
    chosen = choose(db_session, profile, candidate_id, selection.today_in_paris())
    url = f"/offers/{chosen[0].id}"

    assert db_client.put(url, json={"status": "error"}).json()["status"] == "error"
    body = db_client.get("/offers").json()
    assert len(body["offers"]) == 5
    assert str(chosen[0].id) not in [offer["id"] for offer in body["offers"]]
    assert [offer["id"] for offer in body["history"]] == [str(chosen[0].id)]
    assert chosen[0].job.closed_at is not None

    # Signalement annulé.
    db_client.put(url, json={"status": "new"})
    assert chosen[0].job.closed_at is None
