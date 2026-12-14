"""Ollama, Mistral et bascule automatique entre fournisseurs (réponses simulées)."""

import json

import httpx
import pytest

from app.config import get_settings
from app.profile import llm as llm_module
from app.profile.cv_reader import read_cv
from app.profile.llm import (
    LlmError,
    LlmNotConfiguredError,
    LlmQuotaError,
    LlmUnavailableError,
    MockProfileLlm,
    get_profile_llm,
)
from app.profile.llm_providers import (
    FallbackProfileLlm,
    MistralProfileLlm,
    OllamaProfileLlm,
    json_schema,
)
from app.profile.llm_schema import LlmCv
from app.profile.schema import CandidateProfile

CV = read_cv("cv.txt", b"Alex Durand\nalex@example.org\nPython, SQL")


def llm_cv_json(first_name: str = "Alex") -> str:
    identity = {name: "" for name in LlmCv.model_fields["identity"].annotation.model_fields}
    identity["first_name"] = first_name
    headline = {name: "" for name in LlmCv.model_fields["headline"].annotation.model_fields}
    lists = {name: [] for name in LlmCv.model_fields if name not in ("identity", "headline")}
    lists["hard_skills"] = [{"name": "Python", "level": "", "years": "", "evidence": ""}]
    return json.dumps({"identity": identity, "headline": headline, **lists})


def test_json_schema_is_self_contained_and_closed():
    schema = json_schema(LlmCv)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text
    assert schema["additionalProperties"] is False
    assert schema["properties"]["identity"]["additionalProperties"] is False


def test_ollama_sends_schema_and_parses_answer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": llm_cv_json()}, "done": True})

    llm = OllamaProfileLlm(
        "http://ollama:11434", "qwen2.5:3b", transport=httpx.MockTransport(handler)
    )
    data = llm.extract(CV)

    assert data.identity.first_name == "Alex"
    assert seen["stream"] is False
    assert seen["format"]["type"] == "object"
    assert seen["options"]["num_ctx"] >= 8192
    assert "Python, SQL" in seen["messages"][1]["content"]


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(404, json={"error": "model not found"}), LlmUnavailableError),
        (httpx.Response(200, json={"message": {"content": "pas du json"}}), LlmError),
    ],
)
def test_ollama_errors(response, error):
    llm = OllamaProfileLlm("http://o", "m", transport=httpx.MockTransport(lambda r: response))
    with pytest.raises(error):
        llm.extract(CV)


def test_ollama_down_is_unavailable():
    def handler(request):
        raise httpx.ConnectError("refused")

    llm = OllamaProfileLlm("http://o", "m", transport=httpx.MockTransport(handler))
    with pytest.raises(LlmUnavailableError, match="Ollama injoignable"):
        llm.extract(CV)


def test_mistral_request_shape_and_quota_errors():
    seen = {}

    def ok(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": llm_cv_json()}}]},
        )

    MistralProfileLlm("k", "mistral-small-latest", transport=httpx.MockTransport(ok)).extract(CV)
    assert seen["auth"] == "Bearer k"
    assert seen["response_format"]["type"] == "json_schema"
    assert seen["response_format"]["json_schema"]["strict"] is True

    for status in (402, 429):
        llm = MistralProfileLlm(
            "k", "m", transport=httpx.MockTransport(lambda r, s=status: httpx.Response(s))
        )
        with pytest.raises(LlmQuotaError):
            llm.extract(CV)

    with pytest.raises(LlmNotConfiguredError):
        MistralProfileLlm("", "m")


class Failing:
    def __init__(self, error):
        self.error = error
        self.calls = 0

    def extract(self, cv):
        self.calls += 1
        raise self.error

    def interpret(self, profile, message):
        raise self.error


def test_fallback_switches_to_next_provider_on_quota():
    first = Failing(LlmQuotaError("quota"))
    chain = FallbackProfileLlm([("mistral", first), ("mock", MockProfileLlm())])

    data = chain.extract(CV)

    assert first.calls == 1
    assert chain.used == "mock"
    assert data.identity.email == "alex@example.org"


def test_fallback_reports_every_failure():
    chain = FallbackProfileLlm(
        [
            ("ollama", Failing(LlmUnavailableError("arrêté"))),
            ("mistral", Failing(LlmQuotaError("quota"))),
        ]
    )
    with pytest.raises(LlmError, match="ollama : arrêté.*mistral : quota"):
        chain.extract(CV)

    # Chat : seul « mock » ne sait pas répondre -> erreur « non configuré » conservée.
    chain = FallbackProfileLlm([("mock", MockProfileLlm())])
    with pytest.raises(LlmNotConfiguredError):
        chain.interpret(CandidateProfile(), "Bonjour")


def test_provider_list_from_settings(monkeypatch):
    settings = get_settings().model_copy(
        update={"llm_provider": "ollama, mistral ,mock", "mistral_api_key": ""}
    )
    monkeypatch.setattr(llm_module, "get_settings", lambda: settings)

    chain = get_profile_llm()

    # Mistral sans clé est ignoré, les autres sont gardés dans l'ordre.
    assert [name for name, _ in chain.providers] == ["ollama", "mock"]

    settings.llm_provider = "inconnu"
    with pytest.raises(ValueError, match="LLM_PROVIDER inconnu"):
        get_profile_llm()
