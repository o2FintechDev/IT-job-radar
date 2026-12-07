from app.db.repositories import CandidateRepository, DataQualityRepository, JobRepository
from tests.factories import job_data


def test_upsert_creates_then_updates_without_duplicating(db_session):
    repo = JobRepository(db_session)

    first = repo.upsert("sample", "J1", **job_data())
    second = repo.upsert("sample", "J1", **job_data(title="Senior Data Engineer"))

    assert first.id == second.id
    assert repo.count() == 1
    assert repo.get_by_source("sample", "J1").title == "Senior Data Engineer"


def test_list_jobs_is_paginated(db_session):
    repo = JobRepository(db_session)
    for index in range(5):
        repo.upsert("sample", f"J{index}", **job_data())

    assert len(repo.list_jobs(limit=2, offset=0)) == 2
    assert len(repo.list_jobs(limit=2, offset=4)) == 1
    assert repo.count() == 5


def test_create_candidate_and_add_skills(db_session):
    repo = CandidateRepository(db_session)
    candidate = repo.create(
        full_name="Candidat Test", years_of_experience=1, desired_roles=["Data Analyst"]
    )
    repo.add_skill(
        candidate.id,
        skill="postgres",
        skill_normalized="PostgreSQL",
        source="cv",
        confidence=0.9,
    )

    loaded = repo.get(candidate.id)

    assert loaded is not None
    assert loaded.desired_roles == ["Data Analyst"]
    assert [s.skill_normalized for s in repo.list_skills(candidate.id)] == ["PostgreSQL"]


def test_add_data_quality_issue(db_session):
    issue = DataQualityRepository(db_session).add(
        entity_type="job",
        entity_id="J1",
        issue_type="missing_description",
        message="Description absente",
        severity="error",
    )

    assert issue.id is not None
    assert issue.severity == "error"
