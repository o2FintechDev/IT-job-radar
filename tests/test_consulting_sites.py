"""Sociétés de conseil et cabinets de recrutement, avec des réponses simulées au format réel."""

import html
import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx

from app.ingestion.consulting_sites import (
    AstekSource,
    LhhSource,
    MichaelPageSource,
    PwcSource,
    SynantoSource,
    TeamtailorSource,
    ViverisSource,
)
from app.ingestion.http import PoliteClient

BASE = "https://jobs.acme.com"
NOW = datetime.now(UTC)
OLD = NOW - timedelta(days=90)


def collect(source_class, pages: dict):
    """Lit un faux site : adresse (sans le domaine) -> texte ou données JSON."""

    def handler(request: httpx.Request) -> httpx.Response:
        page = pages.get(str(request.url).removeprefix(BASE))
        if page is None:
            return httpx.Response(404)
        if isinstance(page, str):
            return httpx.Response(200, text=page)
        return httpx.Response(200, json=page)

    client = PoliteClient(
        transport=httpx.MockTransport(handler), min_interval=0, sleep=lambda _: None
    )
    source = source_class("acme", "Acme", BASE, client=client)
    return source, list(source.fetch(since_days=30, limit=100))


def posting(title="Data Analyst H/F", **fields) -> str:
    data = {
        "@type": "JobPosting",
        "title": title,
        "description": "Python et SQL",
        "datePosted": NOW.strftime("%Y-%m-%d"),
        "jobLocation": {"address": {"addressLocality": "Lyon", "addressCountry": "FR"}},
        **fields,
    }
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def test_astek_title_city_and_no_recruiter_address():
    def job(number: int, title: str, city: str) -> dict:
        return {
            "id": number,
            "date_gmt": NOW.strftime("%Y-%m-%dT%H:%M:%S"),
            "link": f"{BASE}/job/{number}/",
            "title": {"rendered": title},
            "content": {"rendered": "<p>SQL</p>"},
            "meta": {"_job_location": city, "_application": "prenom.nom@astek.net"},
            "class_list": ["job_listing", "job-type-cdi"],
        }

    jobs = [
        job(1, "Data Analyst &#8211; Lille, France (H/F)", "Lille"),
        job(2, "Data Scientist &#8211; Warsaw, Poland (F/M)", "Warsaw"),
    ]
    source, found = collect(AstekSource, {"/wp-json/wp/v2/job-listings?per_page=100&page=1": jobs})
    (offer,) = found
    assert (offer.title, offer.location, offer.contract) == ("Data Analyst", "Lille", "cdi")
    assert "astek.net" not in repr(offer)
    assert source.open_ids == {"1", "2"}


def test_teamtailor_keeps_french_places():
    def item(number: int, country: str) -> str:
        return (
            f"<item><title>Data Engineer H/F</title><description>SQL</description>"
            f"<pubDate>{format_datetime(NOW)}</pubDate><link>{BASE}/jobs/{number}</link>"
            f"<remoteStatus>hybrid</remoteStatus><guid>{number}</guid><tt:locations><tt:location>"
            f"<tt:zip>59800</tt:zip><tt:city>Lille</tt:city><tt:country>{country}</tt:country>"
            f"</tt:location></tt:locations></item>"
        )

    feed = f'<rss xmlns:tt="urn:x"><channel>{item(1, "France")}{item(2, "Maroc")}</channel></rss>'
    _, (offer,) = collect(TeamtailorSource, {"/jobs.rss?offset=0": feed})
    assert (offer.source_job_id, offer.location, offer.remote) == ("1", "Lille", "hybrid")


def test_viveris_ignores_offers_left_untouched():
    def row(number: int) -> str:
        text = html.escape("<p>Python</p>")
        return (
            f'<tr data-offer="{number}" data-saisie1="Data Engineer H/F" data-activite="CDI" '
            f'data-pays="FRANCE" data-region="Occitanie" data-listerecrut6="Toulouse" '
            f'data-memo1="{text}" onclick="document.location.href=\'{BASE}/emplois/{number}/\';">'
            f"<td></td></tr>"
        )

    sitemap = "".join(
        f"<url><loc>{BASE}/emplois/{number}/</loc>\n<lastmod>{date.isoformat()}</lastmod></url>"
        for number, date in ((1, NOW), (2, OLD))
    )
    _, (offer,) = collect(
        ViverisSource, {"/job-sitemap1.xml": sitemap, "/emplois/": row(1) + row(2)}
    )
    assert (offer.source_job_id, offer.location, offer.contract) == ("1", "Toulouse", "CDI")
    assert offer.description == "<p>Python</p>"


def test_pwc_list_without_text():
    job = {
        "jobreqid": "1WD",
        "title": "Data Analyst - F/H",
        "location": "Lyon",
        "date": NOW.strftime("%Y-%m-%d"),
        "iso": "FRA",
        "jobtype": "CDI - Contrat à durée indéterminée",
        "specialism": "Data",
        "apply": "https://pwc.example/job/1WD/apply",
    }
    page = f"<script> var jsondata = {json.dumps([job])}; var x = [];</script>"
    _, (offer,) = collect(
        PwcSource,
        {
            "/experimentes-offres.html": page,
            "/jeunes-diplomes-offres.html": "<script>var jsondata = [];</script>",
        },
    )
    assert offer.url == "https://pwc.example/job/1WD"
    assert "Data" in offer.description


def test_synanto_offers_hosted_elsewhere():
    items = (
        f'<div class="single-item" data-cp="69" data-type="CDI"> <a href="{BASE}/emploi-7-999">'
        f"<h3>Data Analyst<br>(F/H)</h3></a></div>"
    )
    _, (offer,) = collect(
        SynantoSource, {"/wp-admin/admin-ajax.php": items, "/emploi-7-999": posting()}
    )
    assert (offer.source_job_id, offer.contract) == ("emploi-7-999", "CDI")


def test_michael_page_reads_every_page():
    def tile(number: int | str) -> str:
        path = f"/job-detail/data-analyst-hf/ref/jn-{number}"
        return (
            f'<div about="{path}" class="job-tile search-job-tile"><h3><a href="{path}">'
            f'Data Analyst H/F</a></h3><div class="job-contract-type"><i></i> CDI</div></div>'
        )

    _, offers = collect(
        MichaelPageSource,
        {
            "/jobs/technology?page=0": tile(1) + '<a href="/jobs/technology?page=1">',
            "/jobs/technology?page=1": tile(2),
            "/jobs/data?page=0": tile(2) + tile("012020-3"),  # janvier 2020 : pas lue
            "/job-detail/data-analyst-hf/ref/jn-1": posting(),
            "/job-detail/data-analyst-hf/ref/jn-2": posting(),
        },
    )
    assert [(o.source_job_id, o.contract) for o in offers] == [("jn-1", "CDI"), ("jn-2", "CDI")]


def test_lhh_addresses_without_accents():
    path = "/fr-fr/offres-emploi/dveloppeur-java-h-f-lyon-rhone/123"
    other = "/fr-fr/offres-emploi/comptable-h-f-lyon-rhone/124"
    urls = "".join(f"<url><loc>{BASE}{p}</loc></url>" for p in (path, other))
    company = {"name": "acme"}
    _, (offer,) = collect(
        LhhSource,
        {
            "/sitemap-jobs-france-fr.xml": urls,
            path: posting("Développeur Java", hiringOrganization=company),
        },
    )
    assert (offer.source_job_id, offer.title, offer.company) == ("123", "Développeur Java", "Acme")
