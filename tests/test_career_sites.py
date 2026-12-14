"""Sites carrière des grands groupes, avec des réponses simulées au format réel."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.ingestion.career_sites import (
    AccentureSource,
    AvatureSource,
    CapgeminiSource,
    PhenomSource,
    SchneiderSource,
    SitemapSource,
    SuccessFactorsSource,
    SuccessFactorsTilesSource,
    TalentrySource,
)
from app.ingestion.http import PoliteClient
from app.ingestion.offer_page import read_job_posting
from app.ingestion.registry import build_source, load_configs
from app.ingestion.robots import RobotRules

BASE = "https://jobs.acme.com"
NOW = datetime.now(UTC)
OLD = NOW - timedelta(days=90)


class Site:
    """Faux site : adresse -> contenu (texte, dict JSON ou code d'erreur)."""

    def __init__(self, pages: dict):
        self.pages = {f"{BASE}/robots.txt": 404, **pages}
        self.seen: list[str] = []

    def client(self) -> PoliteClient:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            self.seen.append(url)
            page = self.pages.get(url, 404)
            if isinstance(page, int):
                return httpx.Response(page)
            if isinstance(page, dict):
                return httpx.Response(200, json=page)
            return httpx.Response(200, text=page)

        return PoliteClient(
            transport=httpx.MockTransport(handler), min_interval=0, sleep=lambda _: None
        )


def fetch(source, known=()):
    return list(source.fetch(since_days=30, limit=100, known_ids=frozenset(known)))


def posting(title="Data Engineer F/H", country="France", date=NOW, **fields) -> str:
    data = {
        "@type": "JobPosting",
        "title": title,
        "description": "Python et SQL",
        "datePosted": date.strftime("%Y-%m-%d"),
        "hiringOrganization": {"name": "Acme Digital"},
        "jobLocation": {"address": {"addressLocality": "12 rue X", "addressCountry": country}},
        **fields,
    }
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


# --- robots.txt --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rules", "path", "allowed"),
    [
        ("User-agent: *\nDisallow: /", "/x", False),
        ("User-agent: *\nDisallow:", "/x", True),
        ("User-agent: *\nAllow: /*/careers\nDisallow: /", "/fr/careers/1", True),
        ("User-agent: *\nAllow: /nos-offres?page=*\nDisallow: /*?*", "/nos-offres?page=2", True),
        ("User-agent: *\nAllow: /nos-offres?page=*\nDisallow: /*?*", "/nos-offres?q=a", False),
        ("User-agent: *\nDisallow: /recherche-d%27offres", "/recherche-d'offres/1", False),
        ("User-agent: *\nDisallow: /a$", "/ab", True),
        ("User-agent: Autre\nDisallow: /", "/x", True),
        ("User-agent: *\nAllow: /\n\nUser-agent: radar\nDisallow: /", "/x", False),
    ],
)
def test_robot_rules(rules, path, allowed):
    assert RobotRules(rules).allows(f"https://a.org{path}", "radar/0.1 (+https://x)") is allowed


# --- Plan du site --------------------------------------------------------------------------


def sitemap(*urls: str) -> str:
    return "<urlset>" + "".join(f"<url><loc>{url}</loc></url>" for url in urls) + "</urlset>"


DATA = f"{BASE}/en/job/nanterre/data-engineer-f-h/1440/1001"
PALAISEAU = f"{BASE}/en/job/palaiseau/devops-engineer/1440/1002"
FOREIGN = f"{BASE}/en/job/auckland/data-engineer/1440/1003"
BUILDING = f"{BASE}/en/job/paris/chef-de-chantier-f-h/1440/1004"
BELGIAN = f"{BASE}/en/job/liege/data-analyst-f-h/1440/1005"
OLDER = f"{BASE}/en/job/lyon/data-analyst-f-h/1440/1006"


def sitemap_site(**pages) -> Site:
    return Site(
        {
            f"{BASE}/sitemap.xml": sitemap(
                f"{BASE}/en/category/it", DATA, PALAISEAU, FOREIGN, BUILDING, BELGIAN, OLDER
            ),
            DATA: posting(),
            PALAISEAU: posting(title="DevOps Engineer", country=""),
            BELGIAN: posting(country="Belgium"),
            OLDER: posting(date=OLD),
            **pages,
        }
    )


def test_sitemap_reads_only_unknown_french_it_offers():
    site = sitemap_site()
    source = SitemapSource("acme", "Acme", BASE, "/en/job/", client=site.client())
    jobs = fetch(source, known=["1002"])
    assert [(j.source_job_id, j.title, j.location) for j in jobs] == [
        ("1001", "Data Engineer", "Nanterre")
    ]
    assert jobs[0].company == "Acme Digital"
    assert not {PALAISEAU, FOREIGN, BUILDING} & set(site.seen)
    # Lues pour rien : elles ne le seront plus.
    assert source.skipped_ids == {"1005", "1006"}
    assert len(source.open_ids) == 6


def test_site_rules_are_respected():
    site = sitemap_site(**{f"{BASE}/robots.txt": "User-agent: *\nDisallow: /en/job/"})
    with pytest.raises(PermissionError):
        fetch(SitemapSource("acme", "Acme", BASE, "/en/job/", client=site.client()))
    assert DATA not in site.seen


def test_one_unreadable_offer_does_not_stop_the_others():
    source = SitemapSource(
        "acme", "Acme", BASE, "/en/job/", client=sitemap_site(**{DATA: 403}).client()
    )
    assert [j.source_job_id for j in fetch(source)] == ["1002"]
    assert "1001" not in source.skipped_ids  # sera retentée


def test_removed_offer_is_not_read_again():
    source = SitemapSource(
        "acme", "Acme", BASE, "/en/job/", client=sitemap_site(**{DATA: 404}).client()
    )
    fetch(source)
    assert "1001" in source.skipped_ids


# --- SuccessFactors ---------------------------------------------------------------------------


def sf_row(number: int, title: str, date: datetime = NOW) -> str:
    return (
        f'<tr class="data-row"><td><a href="/job/Paris-X/{number}/" class="jobTitle-link">'
        f'{title}</a><span class="jobDate">{date.strftime("%b %d, %Y")}</span></td></tr>'
    )


SF_PAGE = """<div itemtype="http://schema.org/JobPosting">
<span itemprop="jobLocation"><meta itemprop="streetAddress" content="Courbevoie, FR, 92400"></span>
<meta itemprop="datePosted" content="{date}">
<meta itemprop="hiringOrganization" content="Acme">
<span itemprop="title">Data Analyst (F/H)</span>
<span itemprop="description"><p>SQL <span>et</span> Python</p><span></span>Fin</span><p>Pied</p>
</div>"""


def test_successfactors_pages():
    search = f"{BASE}/search/?q=&locationsearch=France&startrow="
    total = '<span class="paginationLabel">Results <b>1 - 2</b> of <b>3</b></span>'
    site = Site(
        {
            f"{search}0": sf_row(1, "Data Analyst &amp; BI") + sf_row(2, "Comptable") + total,
            f"{search}2": sf_row(3, "Data Engineer", OLD) + total,
            f"{BASE}/job/Paris-X/1/": SF_PAGE.format(date=NOW.strftime("%a %b %d 02:00:00 UTC %Y")),
        }
    )
    source = SuccessFactorsSource("acme", "Acme", BASE, client=site.client())
    (job,) = fetch(source)
    assert (job.title, job.location, job.postal_code) == (
        "Data Analyst",
        "92400 Courbevoie",
        "92400",
    )
    assert job.published_at.date() == NOW.date()
    assert job.description.split() == ["SQL", "et", "Python", "Fin"]
    assert source.open_ids == {"1", "2", "3"}


@pytest.mark.parametrize(
    ("place", "location"),
    [
        ("Lyon, France, 69004 ", "69004 Lyon"),
        ("France - Noyelles Les Seclin", "Noyelles Les Seclin"),
    ],
)
def test_new_successfactors_page(place, location):
    draft = read_job_posting(
        f'<span itemprop="title">DevOps</span><span class="x">{place}</span>'
        '<span itemprop="description">Un</span><span itemprop="description">Deux</span>'
    )
    assert (draft.location, draft.country) == (location, "France")
    assert draft.description.split() == ["Un", "Deux"]


def test_successfactors_tiles_stop_before_other_countries():
    def page(*numbers: int) -> str:
        return '<ul data-per-page="2">' + "".join(
            f'<li data-url="/job/PARIS-Data/{number}/"><a class="jobTitle-link" href="#">'
            f"Data Engineer (F/H)</a></li>"
            for number in numbers
        )

    url = f"{BASE}/search/?q=&locationsearch=France&startrow="
    offer = (
        '<meta itemprop="streetAddress" content="PARIS, FR, 75017">'
        '<span data-careersite-propertyid="customfield1">\n CDI</span>'
        '<span itemprop="description">SQL</span><span itemprop="description">SQL</span>'
    )
    both = offer + '<meta itemprop="streetAddress" content="LYON, FR, 69003">'
    pages = {f"{url}0": page(1, 2), f"{url}2": page(3), f"{url}3": page(9)}
    site = Site({**pages, **{f"{BASE}/job/PARIS-Data/{n}/": offer for n in (1, 3, 9)}})
    site.pages[f"{BASE}/job/PARIS-Data/2/"] = both
    jobs = fetch(SuccessFactorsTilesSource("ovh", "OVHcloud", BASE, client=site.client()))
    assert [job.source_job_id for job in jobs] == ["1", "2", "3"]
    assert (jobs[0].location, jobs[0].contract, jobs[0].description) == (
        "75017 PARIS",
        "CDI",
        "SQL",
    )
    assert jobs[1].location == "PARIS, LYON"


# --- TotalEnergies, SNCF, Capgemini --------------------------------------------------------------


def av_article(number: int, title: str, country: str, date: datetime) -> str:
    return (
        f'<div class="article article--result"><a class="link" '
        f'href="{BASE}/JobDetail/x/{number}"> {title} </a><ul>'
        f'<li class="list-item list-item-jobCreationDate">{date.strftime("%d-%m-%Y")}</li>'
        f'<li class="list-item list-item-jobCountry">{country}</li>'
        f'<li class="list-item list-item-employmentType">CDI</li></ul></div>'
    )


def av_field(name: str, value: str) -> str:
    return f'<dl class="article__content__view__field "><dt>{name}</dt><dd>{value}</dd></dl>'


def test_avature_stops_at_the_first_old_offer():
    site = Site(
        {
            f"{BASE}/SearchJobs/?jobRecordsPerPage=20&jobOffset=0": av_article(
                1, "Data Analyst H/F", "France", NOW
            )
            + av_article(2, "Data Analyst", "Ouganda", NOW)
            + av_article(3, "Data Engineer", "France", OLD),
            f"{BASE}/JobDetail/x/1": av_field("Ville", "NANTERRE")
            + av_field("Société employeur", "Acme SE")
            + av_field("Expérience", "Moins de 3 ans")
            + av_field("Activités", "Python"),
        }
    )
    source = AvatureSource("total", "Acme", BASE, client=site.client())
    (job,) = fetch(source)
    assert (job.company, job.location, job.contract) == ("Acme SE", "Nanterre", "CDI")
    assert job.description == "Activités\nPython"
    assert source.open_ids is None  # liste incomplète : ne ferme aucune offre


def talentry_page(title: str, department: str = "Conduite") -> str:
    offer = {
        "title": title,
        "department": department,
        "company": "SNCF Voyageurs",
        "location": "Pantin, Seine Saint-Denis (93)",
        "customTags": [{"id": "187", "value": "CDI"}, {"id": "191", "value": "Débutant"}],
        "description": f"Publiée le {NOW.strftime('%d/%m/%Y')}<br>SQL",
        "publicationDate": OLD.isoformat(),
        "contactPersonEmail": "personne@example.org",
    }
    data = json.dumps({"props": [{"value": offer}]})
    return f'<script id="__NEXT_DATA__" type="application/json">{data}</script>'


def test_talentry_uses_the_displayed_date():
    url = f"{BASE}/nos-offres"
    site = Site(
        {
            f"{BASE}/sitemap-jobs.xml": sitemap(f"{url}/1", f"{url}/2", f"{url}/3"),
            f"{url}/1": talentry_page("Responsable interfaces", "Informatique et Digital"),
            f"{url}/2": talentry_page("Conducteur de train"),
            f"{url}/3": "<html></html>",
        }
    )
    source = TalentrySource("sncf", "SNCF", BASE, client=site.client())
    (job,) = fetch(source)
    assert (job.contract, job.experience) == ("CDI", "Débutant")
    assert job.published_at.date() == NOW.date()
    assert "personne@example.org" not in str(job)
    assert source.skipped_ids == {"2", "3"}


def test_capgemini_interface():
    api = f"{BASE}/wp-json/llm/v1/jobs"
    item = {"title": "Data Engineer", "location": "Lyon, Nantes", "html_url": f"{BASE}/jobs/7/"}
    site = Site(
        {
            f"{api}?country_code=fr-fr&size=50&page=1": {
                "total_pages": 1,
                "items": [
                    {**item, "id": "7-fr_FR+x", "llm_url": f"{api}/7"},
                    {**item, "id": "8-fr_FR+x", "title": "Comptable", "llm_url": f"{api}/8"},
                ],
            },
            f"{api}/7": {"content": "SQL", "brand": "Sogeti", "contract_type": "CDI"},
        }
    )
    (job,) = fetch(CapgeminiSource("cap", "Capgemini", BASE, client=site.client()))
    assert (job.source_job_id, job.company, job.location) == ("7", "Sogeti", "Lyon, Nantes")


def test_accenture_reads_each_number_once():
    link = f"{BASE}/fr-fr/careers/jobdetails?id=R{{}}_fr-fr"
    paris = {"addressLocality": "Paris", "postalCode": "unavailable", "addressCountry": "France"}
    site = Site(
        {
            f"{BASE}/jobpostings-sitemap.xml": sitemap(*(link.format(n) for n in (1, 2, 3))),
            link.format(1): posting(jobLocation=[{"address": paris}]),
            link.format(2): posting(title="Comptable F/H"),
        }
    )
    source = AccentureSource("accenture", "Accenture", BASE, client=site.client())
    (job,) = fetch(source, known=["R3"])
    assert (job.source_job_id, job.location) == ("R1", "Paris")
    assert source.skipped_ids == {"R2"}
    assert link.format(3) not in site.seen


def test_phenom_reads_every_page_of_the_french_search():
    def job(number: int, title: str, date: datetime = NOW) -> dict:
        return {
            "jobId": f"R{number}",
            "title": title,
            "postedDate": date.isoformat(),
            "contractType": "CDI",
        }

    pages = {
        0: [job(1, "Data Engineer F/H"), job(2, "Comptable F/H")],
        2: [job(3, "Data Analyst F/H", OLD)],
    }
    read: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/widgets":
            query = json.loads(request.content)
            assert "France" in query["selected_fields"]["country"]
            data = {"totalHits": 3, "data": {"jobs": pages[query["from"]]}}
            return httpx.Response(200, json={"refineSearch": data})
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        read.append(request.url.path)
        return httpx.Response(200, text=posting())

    client = PoliteClient(transport=httpx.MockTransport(handler), min_interval=0)
    source = PhenomSource("orange", "Orange", f"{BASE}/fr/fr", client=client)
    (found,) = fetch(source)
    assert (found.source_job_id, found.contract) == ("R1", "CDI")
    assert read == ["/fr/fr/job/R1/Data-Engineer-F-H"]
    assert source.open_ids == {"R1", "R2", "R3"}


def test_schneider_keeps_open_it_offers_in_france():
    def job(number: int, **fields) -> dict:
        data = {
            "slug": str(number),
            "language": "fr-fr",
            "title": "Data Engineer F/H",
            "description": "SQL",
            "city": "GRENOBLE",
            "country_code": "FR",
            "create_date": NOW.isoformat(),
            "tags2": ["Experienced"],
        }
        return {"data": {**data, **fields}}

    jobs = [job(1), job(2, country_code="HU"), job(3, tags2=["Internal Only"])]
    url = f"{BASE}/api/jobs?country=France&lang=fr-fr&limit=100&page=1"
    site = Site({url: {"jobs": jobs, "totalCount": 3}})
    (found,) = fetch(SchneiderSource("schneider", "Schneider", BASE, client=site.client()))
    assert (found.source_job_id, found.location, found.description) == ("1", "GRENOBLE", "SQL")
    assert found.url == f"{BASE}/jobs/1?lang=fr-fr"


def test_every_configured_source_can_be_built():
    configs = load_configs()
    assert len({build_source(config).name for config in configs}) == len(configs)
