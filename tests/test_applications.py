"""Candidatures : enregistrement depuis une offre, suivi et indicateurs."""

from datetime import UTC, date, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import text

from app.applications.analytics import analyze
from app.applications.service import ApplicationError, update_application
from app.db.models import Application, Job
from app.matching.scorer import role_label
from app.matching.selection import proposals, select_daily, today_in_paris
from app.profile.schema import CandidateProfile, JobSearch, Skill
from app.profile.service import ProfileStore
from tests.factories import job_data

TODAY = date(2026, 12, 14)


@pytest.fixture
def profile():
    return CandidateProfile(
        hard_skills=[Skill(name="Python"), Skill(name="SQL")],
        job_search=JobSearch(target_roles=["Data Engineer"], locations=["Ile-de-France"]),
    )


@pytest.fixture
def offers(db_session, profile):
    """Deux offres proposées aujourd'hui."""
    candidate_id = ProfileStore(db_session).save(profile).id
    for number in (1, 2):
        fields = job_data(
            source="test",
            source_job_id=str(number),
            title=f"Data Engineer {number}",
            company=f"Entreprise {number}",
            region="Île-de-France",
            contract_type="CDI",
            category=["data_ia"],
            description="Python, SQL et Airflow. Débutants acceptés.",
            published_at=datetime.now(UTC),
        )
        db_session.add(Job(**fields))
    return select_daily(db_session, profile, candidate_id, is_closed=lambda url: False)


def apply(client, match):
    return client.put(f"/offers/{match.id}", json={"status": "applied"})


def test_applying_copies_the_offer_and_removes_it_from_proposals(
    db_client, db_session, profile, offers
):
    assert apply(db_client, offers[0]).status_code == 200
    assert apply(db_client, offers[0]).status_code == 200  # double clic

    [item] = db_client.get("/applications").json()
    assert item["title"] == offers[0].job.title
    assert item["description"].startswith("Python, SQL")
    assert item["missing_skills"] == ["Airflow"]
    assert item["applied_on"] == today_in_paris().isoformat()
    assert (item["status"], item["days_waiting"], item["to_follow_up"]) == ("waiting", 0, False)

    body = db_client.get("/offers").json()
    assert [o["title"] for o in body["offers"]] == [offers[1].job.title]
    assert body["applied_today"] == 1

    tomorrow = today_in_paris() + timedelta(days=1)
    again = select_daily(
        db_session, profile, offers[0].candidate_id, today=tomorrow, is_closed=lambda url: False
    )
    assert again == []


def test_application_survives_the_deletion_of_the_job(db_client, db_session, offers):
    apply(db_client, offers[0])
    title = offers[0].job.title
    db_session.delete(offers[0].job)
    db_session.commit()
    db_session.expire_all()
    [item] = db_client.get("/applications").json()
    assert item["title"] == title


def test_oldest_application_first(db_client, offers):
    for match in offers:
        apply(db_client, match)
    second = db_client.get("/applications").json()[1]
    earlier = (today_in_paris() - timedelta(days=12)).isoformat()
    changed = db_client.patch(f"/applications/{second['id']}", json={"applied_on": earlier}).json()
    assert changed["days_waiting"] == 12
    assert changed["to_follow_up"] is True
    assert db_client.get("/applications").json()[0]["id"] == second["id"]


def test_removing_a_mistake_restores_the_offer(db_client, db_session, offers):
    apply(db_client, offers[0])
    url = f"/offers/{offers[0].id}"
    assert db_client.put(url, json={"status": "new"}).status_code == 409
    [item] = db_client.get("/applications").json()
    assert db_client.delete(f"/applications/{item['id']}").status_code == 204
    assert db_client.get("/applications").json() == []
    assert proposals(db_session, offers[0].candidate_id)[0].status == "interested"
    assert len(db_client.get("/offers").json()["offers"]) == 2


def test_invalid_updates(db_client, offers):
    apply(db_client, offers[0])
    [item] = db_client.get("/applications").json()
    url = f"/applications/{item['id']}"
    tomorrow = (today_in_paris() + timedelta(days=1)).isoformat()
    assert db_client.patch(url, json={"applied_on": tomorrow}).status_code == 422
    assert db_client.patch(url, json={"applied_on": None}).status_code == 422
    assert db_client.patch(url, json={"status": "autre"}).status_code == 422
    assert db_client.patch(url, json={"notes": "Rappeler lundi"}).json()["notes"] == (
        "Rappeler lundi"
    )
    unknown = "/applications/00000000-0000-0000-0000-000000000000"
    assert db_client.patch(unknown, json={}).status_code == 404


def test_stats_without_application(db_client):
    assert db_client.get("/applications/stats").json() == {"total": 0}


# --- Étapes et dates ------------------------------------------------------------------


def application(days_ago=10, **fields) -> Application:
    data = {
        "source": "test",
        "title": "Data Analyst",
        "company": "Acme",
        "region": "Occitanie",
        "contract": "CDI",
        "status": "waiting",
        "applied_on": TODAY - timedelta(days=days_ago),
        "score": 80.0,
        "skill_score": 30.0,
        "role_score": 25.0,
        "experience_score": 9.0,
        "location_score": 15.0,
        "contract_score": 5.0,
        "matched_skills": ["SQL"],
        "missing_skills": [],
    }
    return Application(**{**data, **fields})


def test_status_fills_missing_dates():
    item = application()
    update_application(item, {"status": "interview"}, TODAY)
    assert (item.response_on, item.interview_on) == (TODAY, TODAY)
    update_application(item, {"status": "refused"}, TODAY)
    assert item.interview_on == TODAY  # l'entretien reste compté après un refus
    update_application(item, {"status": "waiting"}, TODAY)
    assert (item.response_on, item.interview_on) == (None, None)


def test_dates_change_the_status():
    item = application()
    update_application(item, {"response_on": TODAY - timedelta(days=3)}, TODAY)
    assert item.status == "replied"
    other = application()
    update_application(other, {"interview_on": TODAY + timedelta(days=4)}, TODAY)
    assert (other.status, other.response_on) == ("interview", TODAY)


@pytest.mark.parametrize(
    "changes",
    [
        {"response_on": TODAY + timedelta(days=1)},
        {"response_on": TODAY - timedelta(days=11)},
        {"interview_on": TODAY - timedelta(days=11), "status": "interview"},
    ],
)
def test_inconsistent_dates_are_refused_and_change_nothing(changes):
    item = application()
    with pytest.raises(ApplicationError):
        update_application(item, changes, TODAY)
    assert (item.status, item.response_on) == ("waiting", None)


# --- Indicateurs -----------------------------------------------------------------------


def test_indicators():
    items = [
        application(20, score=90.0, missing_skills=["DAX"]),
        application(10, status="refused", response_on=TODAY - timedelta(days=6), score=70.0),
        application(
            10,
            status="interview",
            response_on=TODAY - timedelta(days=2),
            interview_on=TODAY,
            title="Testeur QA",
            missing_skills=["DAX"],
        ),
        application(0, status="withdrawn", published_at=datetime(2026, 12, 11, 12, tzinfo=UTC)),
    ]
    s = analyze(items, TODAY, follow_up_days=10)
    assert (s["total"], s["this_week"], s["this_month"]) == (4, 1, 3)
    assert (s["responses"], s["response_rate"]) == (2, 50)
    assert (s["average_response_days"], s["median_response_days"]) == (6, 6)
    assert (s["fastest_response_days"], s["slowest_response_days"]) == (4, 8)
    assert (s["waiting"], s["to_follow_up"], s["average_wait_days"]) == (1, 1, 20)
    assert (s["interviews"], s["interview_rate"], s["refusals"]) == (1, 25, 1)
    assert s["average_score"] == 80
    assert s["average_days_after_publication"] == 3
    assert [w["count"] for w in s["by_week"]] == [1, 2, 0, 1]
    assert s["score_parts"][0] == {
        "label": "Compétences",
        "average": 30,
        "maximum": 40,
        "percent": 75,
    }
    assert s["by_role"][0]["label"] == "Data Analyst"
    assert s["by_role"][0]["responses"] == 1
    assert s["missing_skills"] == [{"label": "DAX", "count": 2}]


def test_role_label():
    assert role_label("Ingénieur(e) Data - Lyon") == "Data Engineer"
    assert role_label("Jardinier") == "Autre"


def test_migration_keeps_offers_already_marked_as_applied(db_session, offers, alembic_config):
    """« J'ai postulé » cliqué avant la création de la table applications."""
    offers[0].status = "applied"
    offers[0].decided_at = datetime(2026, 12, 13, 23, 30, tzinfo=UTC)  # le 14 à Paris
    db_session.flush()
    connection = db_session.connection()
    alembic_config.attributes["connection"] = connection
    command.downgrade(alembic_config, "0004")
    command.upgrade(alembic_config, "head")
    rows = connection.execute(text("SELECT title, applied_on FROM applications")).all()
    assert rows == [(offers[0].job.title, date(2026, 12, 14))]
