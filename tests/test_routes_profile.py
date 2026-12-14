"""API du profil, avec le LLM hors ligne ou simulé."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.db.models import Job
from app.main import app
from app.profile.llm import (
    AnthropicProfileLlm,
    LlmError,
    MockProfileLlm,
    ProfileUpdate,
    get_profile_llm,
)
from app.profile.llm_schema import LlmCv
from app.profile.schema import CandidateProfile, CvData, Skill
from tests.factories import job_data

CV = b"Camille Martin\ncamille@example.com\n06 12 34 56 78\nPython, SQL, Excel\n"


class CountingLlm:
    def __init__(self):
        self.extractions = 0

    def extract(self, cv):
        self.extractions += 1
        return CvData(hard_skills=[Skill(name="Python"), Skill(name="Excel")])

    def interpret(self, profile, message):
        return ProfileUpdate(reply="Noté !", add_hard_skills=[Skill(name="VBA")])


@pytest.fixture
def llm(db_client):
    fake = CountingLlm()
    app.dependency_overrides[get_profile_llm] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_profile_llm, None)


def upload(client, content=CV, name="cv.txt", **params):
    return client.post("/profile/cv", files={"file": (name, content)}, params=params)


def test_profile_is_404_before_any_cv(db_client):
    assert db_client.get("/profile").status_code == 404


def test_upload_same_cv_is_not_rescanned(db_client, llm):
    first = upload(db_client)
    assert first.status_code == 200
    assert first.json()["rescanned"] is True
    assert first.json()["cv"]["filename"] == "cv.txt"
    assert first.json()["next_question"]["id"] == "identity.contact"

    assert upload(db_client).json()["rescanned"] is False
    assert upload(db_client, force=True).json()["rescanned"] is True
    assert llm.extractions == 2


def test_upload_rejects_unsupported_file(db_client, llm):
    response = upload(db_client, name="cv.odt")
    assert response.status_code == 422
    assert "Format" in response.json()["detail"]


def test_offline_mode_extracts_contact(db_client):
    app.dependency_overrides[get_profile_llm] = MockProfileLlm
    profile = upload(db_client).json()["profile"]
    assert profile["identity"]["email"] == "camille@example.com"


def test_answer_save_and_chat(db_client, llm):
    upload(db_client)
    answered = db_client.post(
        "/profile/assistant/answer",
        json={
            "question_id": "identity.contact",
            "value": {
                "first_name": "Camille",
                "last_name": "Martin",
                "email": "c@example.com",
                "phone": "0612345678",
                "city": "Lyon",
                "postal_code": "69001",
            },
        },
    )
    assert answered.status_code == 200
    profile = answered.json()["profile"]
    assert profile["identity"]["city"] == "Lyon"

    profile["certifications"] = [{"name": "Permis bateau"}]
    saved = db_client.put("/profile", json=profile).json()
    assert saved["profile"]["certifications"][0]["relevant"] is False

    chat = db_client.post("/profile/assistant/message", json={"message": "J'ai fait du VBA"})
    assert chat.json()["reply"] == "Noté !"
    assert "VBA" in [s["name"] for s in chat.json()["profile"]["hard_skills"]]

    wrong = db_client.post("/profile/assistant/answer", json={"question_id": "nope"})
    assert wrong.status_code == 422


def test_chat_needs_a_llm_in_offline_mode(db_client):
    app.dependency_overrides[get_profile_llm] = MockProfileLlm
    upload(db_client)
    response = db_client.post("/profile/assistant/message", json={"message": "Bonjour"})
    assert response.status_code == 503


def test_training_compares_profile_with_jobs(db_client, db_session, llm):
    upload(db_client)
    now = datetime.now(UTC)
    for index, description in enumerate(
        ["Python, SQL et Power BI", "SQL, Power BI, Azure", "Excel et Power BI"]
    ):
        db_session.add(
            Job(
                **job_data(
                    source="test",
                    source_job_id=str(index),
                    title="Data analyst",
                    description=description,
                    category=["data_ia"],
                    published_at=now,
                )
            )
        )
    db_session.commit()
    profile = db_client.get("/profile").json()["profile"]
    profile["job_search"]["target_roles"] = ["Data analyst"]
    db_client.put("/profile", json=profile)

    training = db_client.get("/profile/training").json()

    assert training["target_categories"] == ["data_ia"]
    assert training["jobs_analyzed"] == 3
    gaps = {gap["skill"]: gap for gap in training["skill_gaps"]}
    assert gaps["Power BI"]["demand_pct"] == 100
    assert any(r.get("certification") for r in gaps["Power BI"]["resources"])
    assert "Python" in {s["skill"] for s in training["strengths"]}
    assert training["certifications"]  # aucune certification utile dans le profil


# --- Client Claude ------------------------------------------------------------------------


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def fake_client(stop_reason="end_turn", parsed=None):
    messages = FakeMessages(SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed))
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def empty_llm_cv() -> LlmCv:
    blank = {name: "" for name in LlmCv.model_fields["identity"].annotation.model_fields}
    headline = {name: "" for name in LlmCv.model_fields["headline"].annotation.model_fields}
    lists = {name: [] for name in LlmCv.model_fields if name not in ("identity", "headline")}
    return LlmCv(identity=blank, headline=headline, **lists)


def test_anthropic_extract_sends_pdf_as_document():
    from app.profile.cv_reader import CvFile

    client, messages = fake_client(parsed=empty_llm_cv())
    llm = AnthropicProfileLlm(client=client)
    cv = CvFile(filename="cv.pdf", extension=".pdf", content=b"%PDF-1.4", text="")

    assert isinstance(llm.extract(cv), CvData)

    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_format"] is LlmCv
    assert call["fallbacks"] == "default"
    assert call["messages"][0]["content"][0]["type"] == "document"


def test_anthropic_refusal_is_reported():
    client, _ = fake_client(stop_reason="refusal")
    with pytest.raises(LlmError, match="refusé"):
        AnthropicProfileLlm(client=client).interpret(CandidateProfile(), "Bonjour")
