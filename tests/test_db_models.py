import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from app.db.models import Candidate, CandidateSkill, Job
from tests.factories import job_data

EXPECTED_TABLES = {
    "candidates",
    "candidate_skills",
    "jobs",
    "job_skills",
    "job_matches",
    "applications",
    "agent_runs",
    "data_quality_issues",
}


def test_all_tables_are_created(test_engine):
    assert EXPECTED_TABLES <= set(inspect(test_engine).get_table_names())


def test_deleting_candidate_cascades_to_skills(db_session):
    candidate = Candidate(full_name="Candidat Test")
    candidate.skills.append(
        CandidateSkill(skill="postgres", skill_normalized="PostgreSQL", source="cv", confidence=0.9)
    )
    db_session.add(candidate)
    db_session.flush()

    db_session.delete(candidate)
    db_session.flush()

    count = db_session.scalar(select(func.count()).select_from(CandidateSkill))
    assert count == 0


def test_job_source_pair_is_unique(db_session):
    db_session.add(Job(source="sample", source_job_id="J1", **job_data()))
    db_session.add(Job(source="sample", source_job_id="J1", **job_data()))

    with pytest.raises(IntegrityError):
        db_session.flush()
