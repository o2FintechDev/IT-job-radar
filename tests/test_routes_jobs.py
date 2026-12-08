import uuid

from app.ingestion.sample_source import SampleSource
from app.jobs.sync_jobs import sync_source


def test_list_jobs_hides_invalid_by_default(db_client, db_session):
    sync_source(db_session, SampleSource(), since_days=31, limit=100)

    body = db_client.get("/jobs").json()
    with_invalid = db_client.get("/jobs", params={"include_invalid": True}).json()

    assert body["total"] == 7  # S-008 (sans description) est masquée
    assert with_invalid["total"] == 8
    assert body["items"][0]["title"] == "Développeur Python / FastAPI"  # la plus récente


def test_list_jobs_filters_and_paginates(db_client, db_session):
    sync_source(db_session, SampleSource(), since_days=31, limit=100)

    cdi = db_client.get("/jobs", params={"contract_type": "CDI"}).json()
    page = db_client.get("/jobs", params={"limit": 2, "offset": 2}).json()

    assert {item["contract_type"] for item in cdi["items"]} == {"CDI"}
    assert cdi["total"] == 3  # S-001, S-002, S-006 (S-008 invalide)
    assert len(page["items"]) == 2
    assert db_client.get("/jobs", params={"limit": 500}).status_code == 422


def test_get_job_detail_and_404(db_client, db_session):
    sync_source(db_session, SampleSource(), since_days=31, limit=100)
    job_id = db_client.get("/jobs").json()["items"][0]["id"]

    detail = db_client.get(f"/jobs/{job_id}")

    assert detail.status_code == 200
    assert "FastAPI" in detail.json()["description"]
    assert db_client.get(f"/jobs/{uuid.uuid4()}").status_code == 404
