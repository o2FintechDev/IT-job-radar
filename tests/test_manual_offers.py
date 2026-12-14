"""Offres ajoutées par l'utilisateur : lecture du lien ou du texte, note, API."""

import json
from datetime import date, timedelta

import httpx
import pytest

from app.db.models import Application, Job, JobMatch
from app.ingestion import offer_page
from app.ingestion.offer_page import (
    OfferDraft,
    OfferPageError,
    TextNeededError,
    clean_url,
    closed_site,
    download_page,
    manual_source,
    page_text,
    read_job_posting,
    source_label,
)
from app.main import app
from app.matching import manual
from app.matching.selection import proposals, select_daily, today_in_paris
from app.profile.llm import LlmError, MockProfileLlm, crop_offer, get_profile_llm, to_offer_draft
from app.profile.llm_providers import json_schema
from app.profile.llm_schema import LlmOffer
from app.profile.schema import CandidateProfile, JobSearch, Skill
from app.profile.service import ProfileStore
from tests.factories import job_data

LINKEDIN = "https://www.linkedin.com/jobs/view/4012345678"
TEXT = "Nous cherchons un Data Engineer en CDI : Python, SQL et Airflow. Débutants acceptés. " * 4


def posting(**fields) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": "Data Engineer (H/F)",
        "description": "&lt;p&gt;Python et SQL&lt;/p&gt;",
        "datePosted": "2026-12-01",
        "employmentType": "FULL_TIME",
        "hiringOrganization": {"@type": "Organization", "name": "Acme"},
        "jobLocation": {"address": {"postalCode": "69003", "addressLocality": "Lyon"}},
        **fields,
    }
    return f'<html><script type="application/ld+json">{json.dumps(data)}</script></html>'


# --- Lecture des liens ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "site"),
    [
        (LINKEDIN, "LinkedIn"),
        ("https://fr.indeed.com/viewjob?jk=1", "Indeed"),
        ("https://www.welcometothejungle.com/fr/companies/x", "Welcome to the Jungle"),
        ("https://www.hellowork.com/fr-fr/emplois/1.html", "HelloWork"),
        ("https://example.org/linkedin.com", None),
        ("https://notlinkedin.com/1", None),
    ],
)
def test_closed_sites(url, site):
    assert closed_site(url) == site


def test_source_labels():
    assert source_label(manual_source(LINKEDIN)) == "LinkedIn"
    assert source_label(manual_source("https://www.acme.fr/job")) == "acme.fr"
    assert source_label(manual_source(None)) == "Autre"
    assert source_label("bpce") == "IT Job Radar"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (" acme.fr/job?id=2&utm_source=x#top ", "https://acme.fr/job?id=2"),
        ("https://www.linkedin.com/jobs/search/?currentJobId=4012345678&f=1", LINKEDIN),
        ("https://fr.linkedin.com/jobs/view/data-engineer-at-acme-4012345678?trk=a", LINKEDIN),
    ],
)
def test_clean_url(url, expected):
    assert clean_url(url) == expected


@pytest.mark.parametrize("url", ["javascript://a.b", "file:///c:/x.txt", "http://localhost/x", "x"])
def test_invalid_links(url):
    with pytest.raises(OfferPageError):
        clean_url(url)


def download(routes: dict[str, httpx.Response], url: str, private: tuple[str, ...] = ()):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return routes.get(str(request.url), httpx.Response(404))

    try:
        result = download_page(
            url,
            transport=httpx.MockTransport(handler),
            is_public=lambda host: host not in private,
        )
    except OfferPageError as exc:
        return exc, seen
    return result, seen


def test_download_follows_redirects():
    routes = {
        "https://a.org/1": httpx.Response(302, headers={"location": "/2"}),
        "https://a.org/2": httpx.Response(200, text="<p>offre</p>"),
    }
    assert download(routes, "https://a.org/1")[0] == ("https://a.org/2", "<p>offre</p>")


def test_closed_site_is_never_called():
    error, seen = download({}, LINKEDIN)
    assert isinstance(error, TextNeededError)
    assert seen == []


@pytest.mark.parametrize("target", ["http://192.168.1.1/admin", LINKEDIN, "ftp://a.org/x"])
def test_redirect_cannot_reach_a_forbidden_address(target):
    routes = {"https://a.org/1": httpx.Response(302, headers={"location": target})}
    error, seen = download(routes, "https://a.org/1", private=("192.168.1.1",))
    assert isinstance(error, OfferPageError)
    assert all(url.startswith("https://a.org/") for url in seen)


@pytest.mark.parametrize(
    ("address", "public"), [("127.0.0.1", False), ("10.0.0.5", False), ("93.184.216.34", True)]
)
def test_private_addresses_are_detected(monkeypatch, address, public):
    monkeypatch.setattr(offer_page.socket, "getaddrinfo", lambda *_: [(0, 0, 0, "", (address, 0))])
    assert offer_page._is_public("a.org") is public


def test_robots_and_errors():
    robots = {"https://a.org/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /")}
    error, seen = download(robots, "https://a.org/1")
    assert isinstance(error, TextNeededError)
    assert "https://a.org/1" not in seen

    gone, _ = download({}, "https://a.org/1")
    assert "n'existe plus" in str(gone)
    assert not isinstance(gone, TextNeededError)

    refused, _ = download({"https://a.org/1": httpx.Response(403)}, "https://a.org/1")
    assert isinstance(refused, TextNeededError)

    loop = {"https://a.org/1": httpx.Response(302, headers={"location": "/1"})}
    assert "redirections" in str(download(loop, "https://a.org/1")[0])


def test_too_large_page(monkeypatch):
    monkeypatch.setattr(offer_page, "MAX_PAGE_BYTES", 10)
    page = {"https://a.org/1": httpx.Response(200, text="x" * 50)}
    assert "trop lourde" in str(download(page, "https://a.org/1")[0])


# --- Analyse de la page ----------------------------------------------------------------


def test_job_posting():
    draft = read_job_posting(posting())
    assert draft.title.startswith("Data Engineer")
    assert (draft.company, draft.location) == ("Acme", "69003 Lyon")
    assert draft.published_on == date(2026, 12, 1)
    assert draft.description == "Python et SQL"


@pytest.mark.parametrize(
    ("fields", "name", "expected"),
    [
        ({"employmentType": ["INTERN"]}, "contract", "Stage"),
        ({"employmentType": "CDI"}, "contract", "CDI"),
        (
            {"jobLocation": {"address": {"postalCode": "Ain", "addressLocality": "Ain (01)"}}},
            "location",
            "Ain (01)",
        ),
        ({"baseSalary": "Non renseigné"}, "salary", None),
        (
            {
                "baseSalary": {
                    "currency": "EUR",
                    "value": {"minValue": 38000, "maxValue": 42000, "unitText": "YEAR"},
                }
            },
            "salary",
            "38000 - 42000 EUR par an",
        ),
    ],
)
def test_job_posting_variants(fields, name, expected):
    assert getattr(read_job_posting(posting(**fields)), name) == expected


def test_page_without_job_posting():
    html = (
        "<head><title>x</title></head><nav>Menu</nav><script>var a</script>"
        "<main><h1>Data Analyst</h1></main><footer>Pied</footer>"
    )
    assert read_job_posting(html) is None
    assert read_job_posting('<script type="application/ld+json">{oups</script>') is None
    assert page_text(html) == "Data Analyst"


# --- Lecture par le LLM ------------------------------------------------------------------


def llm_offer(**fields) -> LlmOffer:
    return LlmOffer(**{**dict.fromkeys(LlmOffer.model_fields, ""), **fields})


def test_schema_keeps_the_title_field():
    schema = json_schema(LlmOffer)
    assert set(schema["required"]) == set(schema["properties"])
    assert "title" in schema["properties"]


def test_offer_is_cropped_from_the_page():
    text = f"Menu\nConnexion\n{TEXT}\nFin de l'annonce.\nAutres offres"
    cropped = crop_offer(text, "Nous cherchons un  Data", "Fin de l'annonce.")
    assert cropped.startswith("Nous cherchons")
    assert cropped.endswith("Fin de l'annonce.")
    # Repères absents ou donnant un extrait trop court : rien n'est perdu.
    assert crop_offer(text, "inventé", "inventé") == text.strip()
    assert crop_offer(text, "Autres offres", "") == text


def test_llm_offer_is_normalized():
    draft = to_offer_draft(
        llm_offer(title="Data Analyst", contract="VIE", published_on="il y a 3 jours"), TEXT
    )
    assert (draft.contract, draft.published_on, draft.company) == ("VIE", None, None)


# --- Enregistrement et API ----------------------------------------------------------------


@pytest.fixture
def profile():
    return CandidateProfile(
        hard_skills=[Skill(name="Python", level="Avancé"), Skill(name="SQL", level="Avancé")],
        job_search=JobSearch(
            target_roles=["Data Engineer"],
            locations=["Ile-de-France"],
            contract_types=["CDI"],
        ),
    )


@pytest.fixture
def candidate_id(db_session, profile):
    return ProfileStore(db_session).save(profile).id


@pytest.fixture
def api(db_client, candidate_id):
    app.dependency_overrides[get_profile_llm] = lambda: MockProfileLlm()
    return db_client


def offer(**fields):
    return {
        "url": LINKEDIN,
        "title": "Data Engineer",
        "company": "Acme",
        "location": "Paris 75009",
        "contract": "CDI",
        "description": TEXT,
        **fields,
    }


def test_draft_from_pasted_text(api):
    text = f"Data Engineer H/F\n{TEXT}"
    body = api.post("/offers/draft", json={"url": LINKEDIN, "text": text}).json()
    assert body["needs_text"] is False
    assert body["offer"]["url"] == LINKEDIN
    assert body["offer"]["contract"] == "CDI"
    assert body["offer"]["description"] == text.strip()


def test_draft_asks_for_the_text(api):
    for request in ({"url": LINKEDIN}, {}):
        body = api.post("/offers/draft", json=request).json()
        assert body["needs_text"] is True
        assert "colle" in body["message"].lower()
    assert api.post("/offers/draft", json={"url": "javascript:1"}).status_code == 422


def test_draft_from_link(api, monkeypatch):
    pages = {"https://a.org/1": posting(), "https://a.org/2": "<main>Chargement</main>"}
    monkeypatch.setattr(manual, "download_page", lambda url: (url, pages[url]))
    body = api.post("/offers/draft", json={"url": "https://a.org/1?utm_source=x"}).json()
    assert (body["offer"]["company"], body["offer"]["url"]) == ("Acme", "https://a.org/1")
    assert api.post("/offers/draft", json={"url": "https://a.org/2"}).json()["needs_text"] is True


def test_draft_reuses_a_collected_offer(api, db_session, monkeypatch):
    db_session.add(
        Job(
            **job_data(
                source="bpce", source_job_id="1", url="https://a.org/3?lang=fr", title="Testeur"
            )
        )
    )
    db_session.flush()
    monkeypatch.setattr(manual, "download_page", lambda url: pytest.fail("site appelé"))
    body = api.post("/offers/draft", json={"url": "https://a.org/3"}).json()
    assert body["offer"]["title"] == "Testeur"


def test_unavailable_llm_keeps_the_text(db_session):
    class Broken:
        def read_offer(self, text):
            raise LlmError("indisponible")

    draft = manual.prepare_draft(db_session, Broken(), None, TEXT)
    assert (draft.title, draft.description) == ("", TEXT.strip())


def test_added_offer_is_scored_and_listed_apart(api):
    created = api.post("/offers", json=offer())
    assert created.status_code == 201
    body = created.json()
    assert (body["manual"], body["source_label"]) == (True, "LinkedIn")
    assert body["region"] == "Île-de-France"
    assert body["score"] >= 60
    listed = api.get("/offers").json()
    assert [o["id"] for o in listed["added"]] == [body["id"]]
    assert listed["offers"] == listed["history"] == []
    assert listed["last_collected_at"] is None


def test_incompatible_offer_is_scored_with_warnings(api):
    body = api.post(
        "/offers", json=offer(title="Comptable", location="Marseille 13001", contract="Stage")
    ).json()
    warnings = " ".join(body["warnings"])
    for expected in ("Métier différent", "lieux acceptés", "n'acceptes pas"):
        assert expected in warnings
    assert body["score"] < 60


def test_already_sent_application(api, db_session):
    sent = today_in_paris() - timedelta(days=3)
    body = api.post("/offers", json=offer(applied_on=sent.isoformat())).json()
    assert body["status"] == "applied"
    assert api.get("/offers").json()["added"] == []
    (application,) = api.get("/applications").json()
    assert application["applied_on"] == sent.isoformat()
    assert (application["source_label"], application["manual"]) == ("LinkedIn", True)
    sites = api.get("/applications/stats").json()["by_source"]
    assert [(s["label"], s["count"]) for s in sites] == [("LinkedIn", 1)]
    assert api.post("/offers", json=offer()).status_code == 409
    assert db_session.query(Application).count() == 1


@pytest.mark.parametrize("url", [LINKEDIN, None])
def test_adding_again_corrects_the_offer(api, db_session, url):
    api.post("/offers", json=offer(url=url, location="Lyon"))
    corrected = api.post("/offers", json=offer(url=url, company="Autre SA"))
    assert corrected.status_code == 201
    assert corrected.json()["company"] == "Autre SA"
    assert db_session.query(Job).count() == db_session.query(JobMatch).count() == 1


def test_offer_already_proposed(api, db_session, profile, candidate_id):
    job = job_data(
        source="bpce",
        source_job_id="1",
        title="Data Engineer",
        url="https://a.org/9",
        description=TEXT,
        region="Île-de-France",
        contract_type="CDI",
        published_at=None,
    )
    db_session.add(Job(**job))
    db_session.flush()
    assert len(select_daily(db_session, profile, candidate_id, is_closed=lambda _: False)) == 1
    assert api.post("/offers", json=offer(url="https://a.org/9")).status_code == 409
    today = today_in_paris().isoformat()
    applied = api.post("/offers", json=offer(url="https://a.org/9", applied_on=today))
    assert applied.json()["status"] == "applied"


def test_added_offers_do_not_use_the_daily_quota(db_session, profile, candidate_id):
    for number in range(3):
        draft = OfferDraft(
            url=f"https://acme.fr/{number}",
            title=f"Data Engineer {number}",
            company="Acme",
            location="Paris",
            description=TEXT,
        )
        manual.add_offer(db_session, profile, candidate_id, draft)
    data = job_data(
        source="bpce",
        source_job_id="1",
        title="Data Engineer cloud",
        company="Acme",
        region="Île-de-France",
        contract_type="CDI",
        description=TEXT,
        published_at=None,
    )
    db_session.add(Job(**data))
    db_session.flush()
    chosen = select_daily(db_session, profile, candidate_id, is_closed=lambda _: False)
    assert [(m.rank, m.job.source) for m in chosen] == [(1, "bpce")]
    assert len(proposals(db_session, candidate_id)) == 4


def test_same_position_seen_elsewhere_is_flagged(api):
    api.post("/offers", json=offer())
    again = api.post("/offers", json=offer(url="https://fr.indeed.com/viewjob?jk=1")).json()
    assert any("Ressemble" in warning for warning in again["warnings"])


@pytest.mark.parametrize(
    "fields",
    [
        {"title": " "},
        {"description": ""},
        {"url": "javascript://a.b"},
        {"applied_on": (date.today() + timedelta(days=3)).isoformat()},
    ],
)
def test_invalid_offers(api, fields):
    assert api.post("/offers", json=offer(**fields)).status_code == 422


def test_adding_needs_a_profile(db_client):
    assert db_client.post("/offers", json=offer()).status_code == 404
