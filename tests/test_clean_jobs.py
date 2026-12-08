from datetime import UTC, datetime

import pytest

from app.ingestion.base import RawJob
from app.processing.clean_jobs import (
    clean_location,
    clean_title,
    department_from,
    detect_remote,
    fingerprint,
    normalize_company,
    normalize_contract,
    normalize_job,
    normalize_region,
    parse_experience,
    region_from_city,
    strip_html,
)


def test_strip_html_keeps_paragraphs_and_lists():
    text = "<p>Missions&nbsp;:</p><ul><li>API <b>Python</b></li><li>SQL</li></ul>"

    assert strip_html(text) == "Missions :\n- API Python\n- SQL"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Développeur Python (H/F)", "Développeur Python"),
        ("Data Engineer confirmé - H/F", "Data Engineer confirmé"),
        ("Administrateur systèmes (F/H/X)", "Administrateur systèmes"),
        ("DevOps H / F", "DevOps"),
    ],
)
def test_clean_title_removes_gender_markers(title, expected):
    assert clean_title(title) == expected


@pytest.mark.parametrize(
    ("contract", "title", "expected"),
    [
        ("Contrat à durée indéterminée", "", "CDI"),
        ("Contrat à durée déterminée - 6 Mois", "", "CDD"),
        ("Contrat d'apprentissage", "", "Alternance"),
        ("Mission intérimaire - 3 Mois", "", "Intérim"),
        (None, "Stage - Data Analyst", "Stage"),
        (None, "Développeur freelance React", "Freelance"),
        (None, "Chef de projet mise en place ERP", None),
    ],
)
def test_normalize_contract(contract, title, expected):
    assert normalize_contract(contract, title) == expected


@pytest.mark.parametrize(
    ("experience", "expected"),
    [
        ("Expérience exigée de 3 An(s)", 3),
        ("Débutant accepté", 0),
        ("18 Mois", 1),
        ("2 ans", 2),
        (None, None),
        ("Expérience souhaitée", None),
    ],
)
def test_parse_experience(experience, expected):
    assert parse_experience(experience) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Poste 100% télétravail", "full"),
        ("Full remote possible", "full"),
        ("Télétravail 2 jours par semaine", "hybrid"),
        ("Pas de télétravail possible", "on_site"),
        ("Supervision réseau. Poste sur site.", "on_site"),
        ("Mode hybride : 3 jours sur site", "hybrid"),
        ("Poste basé à Lyon", None),
    ],
)
def test_detect_remote(text, expected):
    assert detect_remote(text) == expected


@pytest.mark.parametrize(
    ("postal_code", "location", "expected"),
    [
        ("75009", None, "75"),
        ("20000", None, "2A"),
        ("20200", None, "2B"),
        ("97400", None, "974"),
        (None, "69 - Lyon 3e Arrondissement", "69"),
        (None, "Lyon", None),
    ],
)
def test_department_from(postal_code, location, expected):
    assert department_from(postal_code, location) == expected


def test_region_and_location_helpers():
    assert normalize_region("Ile de France") == "Île-de-France"
    assert normalize_region("Région inconnue") is None
    assert normalize_region("IDF") == "Île-de-France"
    assert region_from_city("Paris, France") == "Île-de-France"
    assert region_from_city("Remote - Europe") is None
    assert clean_location("75 - Paris 9e Arrondissement") == "Paris 9e Arrondissement"


def test_fingerprint_ignores_formatting_and_legal_form():
    assert normalize_company("Nébula Data SAS") == "nebula data"
    first = fingerprint("developpeur python", "Nébula Data SAS", "Île-de-France")
    second = fingerprint("developpeur python", "NEBULA DATA", "Ile de France")

    assert first is not None
    assert first == second
    assert fingerprint("developpeur python", None, "Île-de-France") is None


def test_normalize_job_builds_model_fields():
    published = datetime(2026, 12, 1, tzinfo=UTC)
    raw = RawJob(
        source="sample",
        source_job_id="123ABC",
        title="Développeur Python (H/F)",
        description="<p>API FastAPI. Télétravail 2 jours.</p>",
        company="  Nébula   Data ",
        location="75 - Paris 9e Arrondissement",
        postal_code="75009",
        contract="Contrat à durée indéterminée",
        experience="Expérience exigée de 3 An(s)",
        url="https://example.org/1",
        published_at=published,
        payload={"id": "123ABC"},
    )

    fields = normalize_job(raw)

    assert fields["title"] == "Développeur Python"
    assert fields["title_normalized"] == "developpeur python"
    assert fields["company"] == "Nébula Data"
    assert fields["location"] == "Paris 9e Arrondissement"
    assert fields["region"] == "Île-de-France"
    assert fields["contract_type"] == "CDI"
    assert fields["experience_required"] == 3
    assert fields["remote"] == "hybrid"
    assert fields["description"] == "API FastAPI. Télétravail 2 jours."
    assert fields["fingerprint"]
    assert fields["raw_payload"] == {"id": "123ABC"}
