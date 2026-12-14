import httpx

from app.ingestion.http import PoliteClient
from app.ingestion.sample_source import SampleSource


def make_client(handler) -> PoliteClient:
    return PoliteClient(
        transport=httpx.MockTransport(handler), min_interval=0, sleep=lambda _: None
    )


# --- Client HTTP ------------------------------------------------------------


def test_polite_client_retries_on_server_errors_and_honours_retry_after():
    calls = []
    waits = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True})

    client = PoliteClient(
        transport=httpx.MockTransport(handler), min_interval=0, sleep=waits.append
    )

    response = client.get("https://api.example.org/x")

    assert response.status_code == 200
    assert len(calls) == 3
    assert waits == [7.0, 2.0]  # Retry-After, puis attente croissante (1 s x 2^1)
    assert calls[0].headers["User-Agent"].startswith("IT-Job-Radar/")


def test_polite_client_gives_up_after_max_retries():
    client = PoliteClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
        min_interval=0,
        max_retries=2,
        sleep=lambda _: None,
    )

    assert client.get("https://api.example.org/x").status_code == 503


# --- Exemple --------------------------------------------------------------------


def test_sample_source_filters_by_age_and_limit():
    recent = list(SampleSource().fetch(since_days=3, limit=100))
    limited = list(SampleSource().fetch(since_days=31, limit=2))

    assert {job.source_job_id for job in recent} == {"S-001", "S-002", "S-003", "S-008"}
    assert len(limited) == 2
    assert all(job.source == "sample" for job in recent)
