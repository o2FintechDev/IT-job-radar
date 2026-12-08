import pytest

from app.processing.categorize import categorize, is_it_job


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Développeur Python / FastAPI (H/F)", ["developpement"]),
        ("Data Engineer confirmé", ["data_ia"]),
        ("Ingénieur DevOps / SRE", ["devops_cloud"]),
        ("Administrateur systèmes et réseaux", ["infra_reseau"]),
        ("RSSI - Sécurité des Systèmes d'Information", ["infra_reseau", "cybersecurite"]),
        ("Technicien support informatique", ["support"]),
        ("Product Owner", ["gestion_projet_si"]),
        ("Ingénieur test et recette", ["qa_test"]),
        ("Technicien SIG", ["data_ia"]),
        ("Responsable informatique", ["gestion_projet_si"]),
    ],
)
def test_it_titles_are_categorized(title, expected):
    assert categorize(title) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Chargé de recrutement IT",
        "Digital Marketing Manager",
        "Acheteur informatique (IT, Telecom)",
        "Ingénieur commercial IT",
        "Conseiller clientèle particuliers",
        "Comptable fournisseurs",
        "",
    ],
)
def test_non_it_titles_are_rejected(title):
    assert not is_it_job(title)
