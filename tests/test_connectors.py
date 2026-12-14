"""Connecteurs testés avec des réponses simulées, au format réel de chaque API."""

from datetime import UTC, datetime

import httpx
import pytest

from app.ingestion import smartrecruiters
from app.ingestion.bpce_opendata import IT_INDUSTRIES, BpceOpenDataSource, parse_date
from app.ingestion.common import without_personal_data
from app.ingestion.http import PoliteClient
from app.ingestion.job_boards import JobBoardSource
from app.ingestion.smartrecruiters import SmartRecruitersSource
from app.ingestion.talentsoft_rss import TalentsoftRssSource, parse_address, parse_title

RECENT = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def make_client(handler) -> PoliteClient:
    return PoliteClient(
        transport=httpx.MockTransport(handler), min_interval=0, sleep=lambda _: None
    )


def fetch_all(source, **kwargs):
    return list(source.fetch(since_days=30, limit=100, **kwargs))


# --- SmartRecruiters --------------------------------------------------------------------


def sr_posting(job_id: str, name: str) -> dict:
    return {"id": job_id, "name": name, "releasedDate": RECENT}


def sr_detail(job_id: str, name: str) -> dict:
    return {
        "id": job_id,
        "name": name,
        "releasedDate": RECENT,
        "postingUrl": f"https://jobs.smartrecruiters.com/Scalian/{job_id}",
        "location": {"city": "Toulouse", "postalCode": "31000", "hybrid": True},
        "typeOfEmployment": {"label": "Full-time"},
        "experienceLevel": {"label": "Mid-Senior Level"},
        "customField": [{"fieldLabel": "Type de contrat", "valueLabel": "CDI"}],
        "creator": {"name": "Recruteuse Exemple"},
        "jobAd": {
            "sections": {
                "jobDescription": {"title": "Missions", "text": "<p>Développer en Python</p>"},
                "qualifications": {"title": "Profil", "text": "<p>3 ans d'expérience</p>"},
            }
        },
    }


def test_smartrecruiters_fetches_detail_only_for_new_it_jobs(monkeypatch):
    monkeypatch.setattr(smartrecruiters, "PAGE_SIZE", 3)
    detail_calls = []
    postings = [
        sr_posting("1", "Développeur Python"),
        sr_posting("2", "Chargé de recrutement"),  # hors IT : pas d'appel de détail
        sr_posting("3", "Data Engineer"),  # déjà connue : pas d'appel de détail
    ]
    names = {p["id"]: p["name"] for p in postings}

    def handler(request: httpx.Request) -> httpx.Response:
        job_id = request.url.path.rsplit("/", 1)[-1]
        if job_id == "postings":
            assert request.url.params["country"] == "fr"
            offset = int(request.url.params["offset"])
            return httpx.Response(200, json={"content": postings if offset == 0 else []})
        detail_calls.append(job_id)
        return httpx.Response(200, json=sr_detail(job_id, names[job_id]))

    source = SmartRecruitersSource("scalian", "Scalian", "scalian", client=make_client(handler))

    jobs = fetch_all(source, known_ids=frozenset({"3"}))

    assert detail_calls == ["1"]
    job = jobs[0]
    assert (job.title, job.company, job.contract, job.remote) == (
        "Développeur Python",
        "Scalian",
        "CDI",
        "hybrid",
    )
    assert "Développer en Python" in job.description
    assert "creator" not in job.payload  # nom du recruteur non stocké


# --- Ashby, Greenhouse, Lever -----------------------------------------------------------


def test_ashby_keeps_only_french_jobs():
    jobs = [
        {
            "id": "a1",
            "title": "Backend Engineer",
            "location": "Paris",
            "address": {"postalAddress": {"addressCountry": "France"}},
            "workplaceType": "Hybrid",
            "employmentType": "FullTime",
            "publishedAt": RECENT,
            "jobUrl": "https://jobs.ashbyhq.com/x/a1",
            "descriptionHtml": "<p>Go et Kubernetes</p>",
        },
        {
            "id": "a2",
            "title": "Backend Engineer",
            "location": "Palo Alto",
            "address": {"postalAddress": {"addressCountry": "United States"}},
            "publishedAt": RECENT,
        },
    ]
    client = make_client(lambda request: httpx.Response(200, json={"jobs": jobs}))
    source = JobBoardSource("mistral_ai", "Mistral AI", "ashby", "mistral.ai", client=client)

    result = fetch_all(source)

    assert [job.source_job_id for job in result] == ["a1"]
    assert result[0].remote == "hybrid"
    assert result[0].location == "Paris"


def test_greenhouse_unescapes_html_content():
    jobs = [
        {
            "id": 42,
            "title": "Data Engineer",
            "location": {"name": "Paris, France"},
            "first_published": RECENT,
            "absolute_url": "https://job-boards.greenhouse.io/mirakl/jobs/42",
            "content": "&lt;p&gt;Spark &amp;amp; Airflow&lt;/p&gt;",
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["content"] == "true"
        return httpx.Response(200, json={"jobs": jobs})

    source = JobBoardSource("mirakl", "Mirakl", "greenhouse", "mirakl", client=make_client(handler))

    [job] = fetch_all(source)

    assert job.source_job_id == "42"
    assert job.description == "<p>Spark &amp; Airflow</p>"


def test_lever_maps_commitment_and_skips_old_jobs():
    old = int(datetime(2020, 1, 1, tzinfo=UTC).timestamp() * 1000)
    now = int(datetime.now(UTC).timestamp() * 1000)
    postings = [
        {
            "id": "l1",
            "text": "Software Engineer",
            "country": "FR",
            "categories": {"location": "Paris", "commitment": "Permanent"},
            "workplaceType": "remote",
            "createdAt": now,
            "hostedUrl": "https://jobs.lever.co/x/l1",
            "description": "<p>TypeScript</p>",
            "lists": [{"text": "Profil", "content": "<li>React</li>"}],
        },
        {"id": "l2", "text": "Old job", "country": "FR", "categories": {}, "createdAt": old},
    ]
    source = JobBoardSource(
        "swile",
        "Swile",
        "lever",
        "swile",
        client=make_client(lambda request: httpx.Response(200, json=postings)),
    )

    [job] = fetch_all(source)

    assert job.contract == "Permanent"
    assert job.remote == "full"
    assert "React" in job.description


# --- Talentsoft RSS (service public, Crédit Agricole) ------------------------------------

RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
<item>
  <link>https://choisirleservicepublic.gouv.fr/offre-emploi/O077-1/</link>
  <category>Numérique/Administratrice / Administrateur systèmes</category>
  <category>Emploi ouvert aux titulaires et aux contractuels</category>
  <category>3, rue Paul Cézanne : 77000 Melun</category>
  <title>O077261120000990 - Administrateur systèmes - Syndicat Seine-et-Marne Numérique</title>
  <description>&lt;b&gt;Description du poste : &lt;/b&gt;Linux, VMware</description>
  <pubDate>{date}</pubDate>
</item>
<item>
  <link>https://choisirleservicepublic.gouv.fr/offre-emploi/MAE_1/</link>
  <category>Numérique/RSSI</category>
  <category>Emploi ouvert aux titulaires et aux contractuels</category>
  <category>Site Convention - 48 rue de Javel - Paris 15e.</category>
  <title>MAE_c5bf - Responsable sécurité - SSI (F/H)</title>
  <description>Pilotage de la SSI</description>
  <pubDate>{date}</pubDate>
</item>
</channel></rss>"""


def test_talentsoft_rss_parses_items_and_deduplicates_across_feeds():
    date = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S Z")
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, content=RSS.format(date=date).encode("utf-8"))

    source = TalentsoftRssSource(
        "service_public",
        "https://place-ep-recrute.talent-soft.com",
        ["Rss_JobFamily=3522&Rss_JobRegion=208", "Rss_JobFamily=3522&Rss_JobRegion=198"],
        prefiltered_it=True,
        client=make_client(handler),
    )

    jobs = fetch_all(source)

    assert len(requested) == 2
    assert "Rss_JobRegion=208" in requested[0]
    assert [job.source_job_id for job in jobs] == ["O077261120000990", "MAE_c5bf"]
    territorial = jobs[0]
    assert territorial.title == "Administrateur systèmes"
    assert territorial.company == "Syndicat Seine-et-Marne Numérique"
    assert (territorial.postal_code, territorial.location) == ("77000", "Melun")
    assert territorial.contract == "Emploi ouvert aux titulaires et aux contractuels"
    assert jobs[1].company is None  # employeur absent du flux pour les ministères
    assert source.prefiltered_it


def group_source(handler) -> TalentsoftRssSource:
    return TalentsoftRssSource(
        "groupe",
        "https://groupe.example.org",
        [{"query": "Rss_JobRegion=212", "region": "Occitanie"}],
        company_name="Groupe",
        subsidiaries=[{"name": "Filiale", "base_url": "https://filiale.example.org"}],
        client=make_client(handler),
    )


def rss_item(job_id: str) -> str:
    return f"<item><title>{job_id} - Data Analyst</title></item>"


def test_talentsoft_group_prefers_the_subsidiary_name_and_keeps_the_feed_region():
    def handler(request: httpx.Request) -> httpx.Response:
        ids = ["2026-1"] if request.url.host.startswith("filiale") else ["2026-1", "2026-2"]
        items = "".join(rss_item(job_id) for job_id in ids)
        return httpx.Response(200, content=f"<rss><channel>{items}</channel></rss>")

    jobs = fetch_all(group_source(handler))
    assert [(j.source_job_id, j.company, j.region) for j in jobs] == [
        ("2026-1", "Filiale", None),
        ("2026-2", "Groupe", "Occitanie"),
    ]


def test_talentsoft_group_survives_a_broken_subsidiary():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host.startswith("filiale"):
            return httpx.Response(404)
        return httpx.Response(200, content=f"<rss><channel>{rss_item('2026-2')}</channel></rss>")

    assert [j.company for j in fetch_all(group_source(handler))] == ["Groupe"]


def test_talentsoft_group_fails_when_every_site_is_down():
    with pytest.raises(httpx.HTTPStatusError):
        fetch_all(group_source(lambda request: httpx.Response(404)))


def test_talentsoft_title_and_address_parsing():
    assert parse_title("O0912612 - Administrateur réseaux - Mairie de X") == (
        "O0912612",
        "Administrateur réseaux",
        "Mairie de X",
    )
    # Hors emploi-territorial, un tiret dans l'intitulé n'est pas un employeur.
    assert parse_title("VNF_2026-3583 - Architecte Cloud - IA H/F") == (
        "VNF_2026-3583",
        "Architecte Cloud - IA H/F",
        None,
    )
    assert parse_address("1, rue Lucienne Gérain : 93698 Pantin") == ("93698", "Pantin")
    assert parse_address("Site Convention - Paris 15e.") == (None, "Site Convention - Paris 15e")


# --- BPCE open data ---------------------------------------------------------------------


def bpce_record(reference: str, country: str = "France", city: str = "Paris") -> dict:
    return {
        "title": "Chef de Projet Data & IA",
        "referencenumber": reference,
        "lastmodifieddate": datetime.now(UTC).strftime("%d/%m/%Y %I:%M:%S %p"),
        "url": f"https://recrutement.bpce.fr/job/{reference}",
        "organization": "Banque Palatine",
        "city": city,
        "state": "Ile de France",
        "country": country,
        "zipcode": 75008,
        "jobtype": "CDI",
        "jobindustry": "Informatique",
        "description": "Pilotage de projets data.",
        "nom_recruteur_principal": "Prénom Nom",
        "email_recruteur_principal": "prenom.nom",
    }


def test_bpce_filters_it_industries_and_removes_personal_data():
    def handler(request: httpx.Request) -> httpx.Response:
        where = request.url.params["where"]
        assert where.startswith("jobindustry in (")
        assert all(f'"{industry}"' in where for industry in IT_INDUSTRIES)
        records = [bpce_record("B1"), bpce_record("B2", country="Chine")]
        return httpx.Response(200, json={"results": records})

    source = BpceOpenDataSource(client=make_client(handler))

    [job] = fetch_all(source)

    assert job.source_job_id == "B1"
    assert job.company == "Banque Palatine"
    assert job.postal_code == "75008"  # converti en texte
    assert not any("recruteur" in key for key in job.payload)
    assert source.prefiltered_it


def test_bpce_merges_multi_site_offers_into_one_job():
    records = [bpce_record("B1", city=city) for city in ("Paris", "Lyon", "Paris", "Dijon")]
    source = BpceOpenDataSource(
        client=make_client(lambda request: httpx.Response(200, json={"results": records}))
    )

    [job] = fetch_all(source)

    assert job.location == "Paris (+2 autres sites : Lyon, Dijon)"
    assert job.payload["cities"] == ["Paris", "Lyon", "Dijon"]


def test_bpce_date_format_is_day_first():
    assert parse_date("07/12/2026 4:45:57 PM") == datetime(2026, 12, 7, 16, 45, 57, tzinfo=UTC)
    assert parse_date("pas une date") is None


def test_without_personal_data_drops_recruiter_fields():
    payload = {"title": "x", "creator": {"name": "a"}, "email_recruteur": "b", "city": "Lyon"}

    assert without_personal_data(payload) == {"title": "x", "city": "Lyon"}
