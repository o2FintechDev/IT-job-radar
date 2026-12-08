from datetime import UTC, datetime

from app.quality.checks import INCOMPLETE, INVALID, VALID, check_job, quality_status

COMPLETE = {
    "title": "Développeur Python",
    "description": "Développement d'API Python avec FastAPI et PostgreSQL, en équipe produit.",
    "company": "Nébula Data",
    "region": "Île-de-France",
    "contract_type": "CDI",
    "published_at": datetime(2026, 12, 1, tzinfo=UTC),
}


def test_complete_job_is_valid():
    issues = check_job(COMPLETE)

    assert issues == []
    assert quality_status(issues) == VALID


def test_missing_company_makes_job_incomplete():
    issues = check_job({**COMPLETE, "company": None})

    assert [issue.issue_type for issue in issues] == ["missing_company"]
    assert quality_status(issues) == INCOMPLETE


def test_missing_description_makes_job_invalid():
    issues = check_job({**COMPLETE, "description": ""})

    assert "missing_description" in [issue.issue_type for issue in issues]
    assert quality_status(issues) == INVALID
