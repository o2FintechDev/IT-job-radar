"""Bouygues Telecom et SFR, avec des réponses simulées au format réel."""

from datetime import UTC, datetime

import httpx

from app.ingestion.http import PoliteClient
from app.ingestion.telecom_sites import BouyguesTelecomSource, SfrSource

BASE = "https://jobs.acme.com"
TODAY = datetime.now(UTC).strftime("%d/%m/%Y")


def collect(source_class, pages: dict[str, str]):
    def handler(request: httpx.Request) -> httpx.Response:
        page = pages.get(str(request.url).removeprefix(BASE))
        return httpx.Response(200, text=page) if page is not None else httpx.Response(404)

    client = PoliteClient(
        transport=httpx.MockTransport(handler), min_interval=0, sleep=lambda _: None
    )
    source = source_class("acme", "Acme", BASE, client=client)
    return source, list(source.fetch(since_days=30, limit=100))


def test_bouygues_telecom_skips_offers_abroad():
    def card(number: int, place: str) -> str:
        tags = "".join(
            f'<div class="tag"><svg><use xlink:href="icons.svg#{key}"></use></svg> {value} </div>'
            for key, value in (("contract", "CDI"), ("location", place))
        )
        return (
            f'<div class="card-offer enlarge"><h3 class="h3"> Data Analyst F/H </h3>'
            f'<p>Publié le {TODAY}</p>{tags}<a href="{BASE}/data-reference-{number}">Voir</a></div>'
        )

    text = (
        '<div class="offer-summary__content"><ul><li><strong>Lieu</strong>: Lyon </li></ul>'
        "<p>SQL</p></div></section>"
    )
    source, (offer,) = collect(
        BouyguesTelecomSource,
        {
            "/": card(1, "Auvergne-Rhône-Alpes"),
            "/page/2/": card(2, "International"),
            "/data-reference-1": text,
        },
    )
    assert (offer.source_job_id, offer.location, offer.contract) == ("1", "Lyon", "CDI")
    assert offer.region == "Auvergne-Rhône-Alpes"
    assert source.open_ids == {"1", "2"}


def test_sfr_stops_when_pages_repeat():
    page = (
        '<a href="/offer/view/7" title="Détail"><h4>Data Analyst (h/f)</h4></a>'
        '<ul class="liste-fleche">'
        f'<li>Date de publication : <span class="bolder"> {TODAY} </span></li>'
        '<li>Type de contrat : <span class="bolder"> CDI </span></li>'
        '<li>Département / ville : <span class="bolder">Rhône / LYON</span></li></ul>'
    )
    text = '<table><td colspan="2" class="align-left pt-3"><p>SQL</p></td></table>'
    _, (offer,) = collect(
        SfrSource, {"/offer/page/1": page, "/offer/page/2": page, "/offer/view/7": text}
    )
    assert (offer.source_job_id, offer.location, offer.contract) == ("7", "LYON", "CDI")
    assert "SQL" in offer.description
