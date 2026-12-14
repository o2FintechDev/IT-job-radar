"""Lecture des exigences d'une annonce et note d'une offre."""

from datetime import date

import pytest

from app.db.models import Job
from app.matching.requirements import (
    asks_confirmed,
    offer_contract,
    offer_region,
    required_experience,
    role_text,
)
from app.matching.scorer import Candidate, experience_years, load_roles, score_job
from app.processing.clean_jobs import parse_experience, region_from_city
from app.profile.schema import CandidateProfile, Experience, JobSearch, Skill

TODAY = date(2026, 12, 14)


def make_profile(**search) -> CandidateProfile:
    criteria = {
        "target_roles": ["Data Analyst", "QA Engineer"],
        "locations": ["Ile-de-France"],
        "contract_types": ["CDI", "CDD"],
        **search,
    }
    return CandidateProfile(
        hard_skills=[
            Skill(name="Python", level="Avancé"),
            Skill(name="SQL", level="Avancé"),
            Skill(name="AWS (Athena)", level="Notions"),
        ],
        job_search=JobSearch(**criteria),
    )


def make_job(title="Data Analyst", description="Python et SQL.", **fields) -> Job:
    data = {
        "company": "Acme",
        "region": "Île-de-France",
        "contract_type": "CDI",
        "category": ["data_ia"],
        **fields,
    }
    return Job(title=title, description=description, **data)


def score(job, profile=None):
    return score_job(Candidate.from_profile(profile or make_profile(), TODAY), job)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Ingénieur(e) Data", "ingenieur data"),
        ("Consultant.e Data Expérimenté.e", "consultant data experimente"),
        ("Développeur(rice) BI", "developpeur bi"),
        ("Testeuse logiciel", "testeur logiciel"),
        ("Back-end Engineer", "back end engineer"),
    ],
)
def test_role_text_ignores_gender_marks(title, expected):
    assert role_text(title) == expected


@pytest.mark.parametrize(
    ("title", "description", "expected"),
    [
        ("Data Analyst", "Vous justifiez d'au moins 5 ans d'expérience.", 5),
        ("Data Analyst", "Expérience : 3 à 9 ans en data.", 3),
        ("Data Analyst", "4+ years of experience in data.", 4),
        ("Data Analyst", "Vous avez deux ans d’expérience.", 2),
        ("Data Analyst", "Avec 50 ans d’expertise, notre groupe recrute.", None),
        ("Data Analyst", "Fort de 12 ans d'expérience, le groupe recrute.", None),
        ("Data Analyst", "Débutants acceptés.", 0),
        ("Data Analyst", "Une première expérience est un plus.", 1),
        ("Data Analyst Senior", "Python.", 5),
        ("Data Analyst Confirmé", "Python.", 3),
        ("Data Analyst Junior", "Python.", 0),
        ("Data Analyst", "CDD de 2 ans.", None),
    ],
)
def test_required_experience(title, description, expected):
    assert required_experience(title, description) == expected


def test_confirmed_experience_without_years():
    assert asks_confirmed("Vous justifiez d'une expérience significative.")
    assert not asks_confirmed("Une première expérience est appréciée.")


@pytest.mark.parametrize(
    ("declared", "title", "description", "expected"),
    [
        ("CDD", "Data Analyst", "Poste en CDI", "CDD"),
        (None, "Data Analyst en alternance", "", "Alternance"),
        (None, "Data Analyst", "Poste en CDI à Paris", "CDI"),
        (None, "VIE Data Analyst", "", "VIE"),
        (None, "Analyste cycle de vie", "Python", None),
        (None, "Data Analyst", "Première expérience (stage, alternance)", None),
    ],
)
def test_offer_contract(declared, title, description, expected):
    assert offer_contract(declared, title, description) == expected


def test_region_from_title_or_department():
    assert offer_region("Business Analyst - Lyon", None) == "Auvergne-Rhône-Alpes"
    assert offer_region("Analyste", "Ecully (69)") == "Auvergne-Rhône-Alpes"
    assert offer_region("Analyste", "69000") == "Auvergne-Rhône-Alpes"
    assert offer_region("Analyste", "Ailleurs") is None


def test_confirmed_profile_wanted_lowers_a_junior_score():
    v = score(make_job(description="Python. Expérience confirmée exigée."))
    assert v.excluded is None
    assert v.experience_score == 0
    assert any("confirmée" in warning for warning in v.warnings)


def test_criteria_typed_on_one_line_are_split():
    search = JobSearch(target_roles=["Data Analyst, Data Engineer"], locations=["Paris; Lyon"])
    assert search.target_roles == ["Data Analyst", "Data Engineer"]
    assert search.locations == ["Paris", "Lyon"]


def test_internships_count_and_overlaps_count_once():
    profile = CandidateProfile(
        experiences=[
            Experience(start_date="2026-03", end_date="2026-09", contract_type="Stage"),
            Experience(start_date="2026-06", end_date="2026-09"),
            Experience(start_date="2026-12", current=True),
        ]
    )
    assert experience_years(profile, TODAY) == pytest.approx(0.5)


def test_ideal_offer_scores_higher_than_partial_one():
    ideal = score(make_job(description="Python et SQL. Débutants acceptés."))
    partial = score(make_job(description="Python, Snowflake, Databricks et Terraform."))
    assert ideal.excluded is None
    assert ideal.score > 85
    assert ideal.score > partial.score
    assert partial.missing_skills == ["Snowflake", "Databricks", "Terraform"]


def test_score_is_the_sum_of_its_parts():
    v = score(make_job())
    parts = [v.skill_score, v.role_score, v.experience_score, v.location_score, v.contract_score]
    assert v.score == pytest.approx(sum(parts), abs=0.11)


def test_skill_inside_a_longer_label_is_recognised_with_its_level():
    candidate = Candidate.from_profile(make_profile(), TODAY)
    assert candidate.skills["AWS"] == 0.5


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"contract_type": "Stage"}, "contrat"),
        ({"description": "5 ans d'expérience minimum."}, "expérience"),
        ({"title": "Ingénieur réseau", "category": ["infra_reseau"]}, "métier"),
        ({"region": "Bretagne"}, "lieu"),
        ({"title": "Ingénieur banc de test", "category": ["qa_test"]}, "métier"),
    ],
)
def test_incompatible_offers_are_excluded(fields, reason):
    assert score(make_job(**fields)).excluded == reason


def test_excluded_company():
    profile = make_profile(companies_excluded=["ACME SAS"])
    assert score(make_job(), profile).excluded == "entreprise exclue"


def test_missing_information_warns_but_does_not_exclude():
    v = score(make_job(contract_type=None, region=None, description="Python"))
    assert v.excluded is None
    assert len(v.warnings) == 3


def test_national_mobility_keeps_other_regions_with_a_lower_score():
    profile = make_profile(mobility="France")
    away, near = score(make_job(region="Bretagne"), profile), score(make_job(), profile)
    assert away.excluded is None
    assert away.location_score < near.location_score


def test_full_remote_is_accepted_anywhere():
    assert score(make_job(region="Bretagne", remote="full")).location_score == 15


def test_unknown_target_role_is_searched_as_written():
    profile = make_profile(target_roles=["Géomaticien"])
    assert score(make_job(title="Géomaticien H/F"), profile).role_score == 25


def test_roles_file_only_references_existing_roles():
    roles = load_roles()
    assert all(name in roles for role in roles.values() for name in role.related)


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("2 à 5 ans", 2), ("De 6 à 10 ans", 6), ("3-5 ans", 3), ("3 ans", 3), ("10 ans", 10),
        ("Moins de 3 ans", 0), ("18 mois", 1),
    ],
)  # fmt: skip
def test_minimum_experience_is_kept(text, years):
    assert parse_experience(text) == years


@pytest.mark.parametrize(
    ("location", "region"),
    [
        ("Pessac", "Nouvelle-Aquitaine"),
        ("St-Ouen-sur-Seine", "Île-de-France"),
        ("Palaiseau Cedex 91", "Île-de-France"),
        ("Villeurbanne, France", "Auvergne-Rhône-Alpes"),
        ("Grand Paris Sud", "Île-de-France"),
        ("Une phrase qui cite Orange", None),
        (None, None),
    ],
)
def test_region_of_a_city(location, region):
    assert region_from_city(location) == region
