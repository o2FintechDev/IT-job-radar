"""Profil maître : lecture du CV, référentiel, pertinence, chatbot guidé, fusion."""

import io

import pytest

from app.profile import assistant
from app.profile.assistant import Answer, AnswerError, apply_answer, completeness, next_question
from app.profile.cv_reader import CvReadError, read_cv
from app.profile.llm import MockProfileLlm, ProfileUpdate
from app.profile.relevance import assess_certification
from app.profile.schema import CandidateProfile, Certification, CvData, Experience, Skill
from app.profile.service import add_skills, apply_update, profile_from_cv
from app.profile.skills import load_catalog

CV_TEXT = """Camille Martin
camille.martin@example.com - 06 12 34 56 78
linkedin.com/in/camille-martin
Développeuse Python
Expérience : Data analyst chez Exemple SA (Python, SQL, Excel, Power BI)
"""


# --- Lecture du fichier ------------------------------------------------------------------


def test_read_cv_text_and_docx():
    cv = read_cv("cv.txt", CV_TEXT.encode())
    assert cv.text.startswith("Camille Martin")
    assert len(cv.sha256) == 64

    from docx import Document

    document = Document()
    document.add_paragraph("Camille Martin")
    table = document.add_table(rows=1, cols=1)
    table.rows[0].cells[0].text = "Compétences : Docker"
    buffer = io.BytesIO()
    document.save(buffer)
    docx = read_cv("cv.docx", buffer.getvalue())
    assert "Camille Martin" in docx.text
    assert "Docker" in docx.text  # le texte des tableaux est lu


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("cv.odt", b"x", "Format non pris en charge"),
        ("cv.txt", b"", "vide"),
        ("cv.pdf", b"pas un pdf", "illisible"),
    ],
)
def test_read_cv_rejects_bad_files(filename, content, message):
    with pytest.raises(CvReadError, match=message):
        read_cv(filename, content)


# --- Référentiel des compétences -----------------------------------------------------------


def test_catalog_finds_skills_and_ignores_ambiguous_words():
    found = load_catalog().find_in_text(
        "Python/Django, .NET Core, CI/CD et Power BI. C'est un go pour Excel (TCD)."
    )
    assert found == ["Python", "Django", ".NET", "CI/CD", "Power BI", "Excel"]


def test_suggestions_include_vba_for_excel_and_skip_rejected():
    catalog = load_catalog()
    names = [name for name, _ in catalog.suggestions(["Python", "Excel"], [])]
    assert "VBA" in names
    assert names[0] == "SQL"  # suggéré par Python et par Excel

    names = [name for name, _ in catalog.suggestions(["Python", "Excel", "SQL"], ["VBA"])]
    assert "VBA" not in names and "SQL" not in names


def test_add_skills_deduplicates_with_aliases():
    skills = add_skills([Skill(name="PostgreSQL")], [Skill(name="postgres"), Skill(name="Docker")])
    assert [s.name for s in skills] == ["PostgreSQL", "Docker"]
    assert skills[1].category == "devops"


# --- Pertinence des certifications ---------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "relevant"),
    [
        ("AZ-900 Azure Fundamentals", True),
        ("Professional Scrum Master I", True),
        ("TOEIC 850", True),
        ("CACES R489", False),
        ("Permis bateau", False),
    ],
)
def test_certification_relevance(name, relevant):
    ok, reason = assess_certification(Certification(name=name), CandidateProfile())
    assert ok is relevant
    assert reason


def test_user_choice_on_relevance_is_kept():
    profile = CandidateProfile(
        certifications=[
            Certification(name="Permis bateau", relevant=True, relevance_set_by_user=True)
        ]
    )
    updated = apply_update(profile, ProfileUpdate(reply="ok"))
    assert updated.certifications[0].relevant is True


# --- Extraction hors ligne et fusion ----------------------------------------------------


def test_mock_llm_extracts_contact_and_known_skills():
    data = MockProfileLlm().extract(read_cv("cv.txt", CV_TEXT.encode()))
    assert (data.identity.first_name, data.identity.last_name) == ("Camille", "Martin")
    assert data.identity.email == "camille.martin@example.com"
    assert data.identity.phone == "06 12 34 56 78"
    assert "linkedin.com/in/camille-martin" in data.identity.linkedin_url
    assert {"Python", "SQL", "Excel", "Power BI"} <= {s.name for s in data.hard_skills}


def test_new_cv_keeps_what_the_user_added():
    previous = CandidateProfile(
        hard_skills=[Skill(name="Python"), Skill(name="VBA", source="suggestion")],
        certifications=[Certification(name="PSM I", source="utilisateur")],
        rejected_suggestions=["Pandas"],
        confirmed_empty=["projects"],
    )
    previous.job_search.target_roles = ["Data analyst"]

    profile = profile_from_cv(CvData(hard_skills=[Skill(name="SQL")]), previous)

    assert [s.name for s in profile.hard_skills] == ["SQL", "VBA"]  # Python venait du CV
    assert profile.certifications[0].name == "PSM I"
    assert profile.job_search.target_roles == ["Data analyst"]
    assert profile.rejected_suggestions == ["Pandas"]
    assert profile.confirmed_empty == ["projects"]


def test_chat_update_only_adds():
    profile = CandidateProfile(hard_skills=[Skill(name="Python")])
    update = ProfileUpdate(
        reply="C'est noté.",
        add_hard_skills=[Skill(name="VBA"), Skill(name="python")],
        add_experiences=[Experience(job_title="Stagiaire support", company="Orange")],
    )
    profile = apply_update(profile, update)
    assert [s.name for s in profile.hard_skills] == ["Python", "VBA"]
    assert profile.hard_skills[1].source == "utilisateur"
    assert profile.experiences[0].company == "Orange"


# --- Chatbot guidé ------------------------------------------------------------------------


def complete_identity() -> CandidateProfile:
    profile = CandidateProfile()
    profile.identity = profile.identity.model_copy(
        update={
            "first_name": "Camille",
            "last_name": "Martin",
            "email": "c@example.com",
            "phone": "0612345678",
            "city": "Lyon",
            "postal_code": "69001",
        }
    )
    profile.job_search.target_roles = ["Data analyst"]
    profile.experiences = [
        Experience(job_title="Data analyst", company="Exemple", technologies=["SQL"])
    ]
    profile.education = [assistant.Education(degree="Master")]
    return profile


def answer(profile: CandidateProfile, value=None, skip=False) -> CandidateProfile:
    question = next_question(profile)
    assert question is not None
    return apply_answer(profile, Answer(question_id=question.id, value=value, skip=skip))


def test_no_certification_is_recorded_as_aucune_certification():
    profile = complete_identity()
    assert next_question(profile).id == "certifications.has"

    profile = answer(profile, False)

    assert "certifications" in profile.confirmed_empty
    assert completeness(profile)["empty_sections"]["certifications"] == "Aucune certification"
    assert next_question(profile).id != "certifications.has"


def test_certification_yes_then_form_with_relevance_flag():
    profile = answer(complete_identity(), True)
    question = next_question(profile)
    assert question.id == "certifications.add"

    profile = answer(profile, {"name": "CACES R489", "issuer": "INRS", "another": True})
    assert next_question(profile).id == "certifications.add"  # « j'en ai une autre »
    profile = answer(profile, {"name": "AZ-900", "issuer": "Microsoft"})

    first, second = profile.certifications
    assert (first.relevant, second.relevant) == (False, True)  # conservée mais filtrée
    assert first.source == "utilisateur"
    assert next_question(profile).section != "certifications"


def test_required_field_is_enforced():
    profile = answer(complete_identity(), True)
    with pytest.raises(AnswerError, match="obligatoire"):
        answer(profile, {"issuer": "Microsoft"})


def test_skill_suggestions_add_selected_and_reject_others():
    profile = complete_identity()
    profile.hard_skills = [Skill(name="Python"), Skill(name="Excel"), Skill(name="SQL")]
    profile.confirmed_empty = ["certifications", "languages", "projects"]

    question = next_question(profile)
    assert question.id == "skills.suggest"
    offered = [choice.value for choice in question.choices]
    assert "VBA" in offered

    profile = answer(profile, ["VBA"])

    vba = next(s for s in profile.hard_skills if s.name == "VBA")
    assert vba.source == "suggestion"
    assert set(offered) - {"VBA"} <= set(profile.rejected_suggestions)


def test_experience_technologies_feed_hard_skills():
    profile = complete_identity()
    profile.experiences.append(Experience(job_title="Technicien", company="Mairie"))
    profile.confirmed_empty = ["certifications", "languages", "projects"]

    question = next_question(profile)
    assert question.id.startswith("experiences.tech.")
    profile = answer(profile, "GLPI, Active Directory")

    assert profile.experiences[1].technologies == ["GLPI", "Active Directory"]
    assert {"GLPI", "Active Directory"} <= {s.name for s in profile.hard_skills}


def test_skip_and_restart():
    profile = complete_identity()
    profile = answer(profile, skip=True)
    assert next_question(profile).id != "certifications.has"
    profile = assistant.restart(profile)
    assert next_question(profile).id == "certifications.has"


def test_stale_question_is_rejected():
    with pytest.raises(AnswerError):
        apply_answer(complete_identity(), Answer(question_id="headline.summary", value="x"))


def test_catalog_aliases_do_not_shadow_other_skills():
    """Un alias égal au nom d'une autre compétence ferait boucler les suggestions."""
    catalog = load_catalog()
    for skill in catalog.skills:
        assert catalog.get(skill.name).name == skill.name
        for related in skill.related:
            ref = catalog.get(related)
            assert ref is None or ref.name == related, (skill.name, related)


def test_suggestion_loop_ends_when_everything_is_answered():
    profile = complete_identity()
    profile.hard_skills = [Skill(name="Power BI"), Skill(name="Excel")]
    profile.confirmed_empty = ["certifications", "languages", "projects"]
    for _ in range(20):
        question = next_question(profile)
        if question is None or question.id != "skills.suggest":
            break
        profile = answer(profile, [question.choices[0].value])  # en accepte une à chaque fois
    else:
        pytest.fail("Les suggestions reviennent en boucle")


# --- Schémas envoyés à Claude -----------------------------------------------------------


def _walk(schema, defs, seen=None):
    """(champs optionnels, champs à types multiples) d'un schéma transformé."""
    seen = seen if seen is not None else set()
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return 0, 0
        seen.add(name)
        return _walk(defs[name], defs, seen)
    optional = unions = 0
    if "anyOf" in schema or isinstance(schema.get("type"), list):
        unions += 1
    properties = schema.get("properties", {})
    optional += len(set(properties) - set(schema.get("required", [])))
    children = [*properties.values(), *([schema["items"]] if "items" in schema else [])]
    for child in children:
        o, u = _walk(child, defs, seen)
        optional, unions = optional + o, unions + u
    return optional, unions


@pytest.mark.parametrize("model_name", ["LlmCv", "LlmProfileUpdate"])
def test_llm_schemas_respect_structured_output_limits(model_name):
    """L'API refuse plus de 24 champs optionnels et 16 champs à types multiples."""
    from anthropic.lib._parse._transform import transform_schema

    from app.profile import llm_schema

    schema = transform_schema(getattr(llm_schema, model_name))
    optional, unions = _walk(schema, schema.get("$defs", {}))
    assert optional == 0
    assert unions == 0


def test_llm_cv_is_converted_to_profile_data():
    from app.profile.llm_schema import LlmCv, to_cv_data

    identity = {name: "" for name in LlmCv.model_fields["identity"].annotation.model_fields}
    identity.update(first_name="Alex", driving_license="oui")
    headline = {"current_title": "Data analyst", "summary": "", "years_of_experience": "2,5",
                "seniority": ""}  # fmt: skip
    skill = {"name": "postgres", "level": "", "years": "3 ans", "evidence": "Stage"}
    lists = {name: [] for name in LlmCv.model_fields if name not in ("identity", "headline")}
    lists["hard_skills"] = [skill]
    lists["interests"] = ["Échecs", " "]

    data = to_cv_data(LlmCv(identity=identity, headline=headline, **lists))

    assert data.identity.first_name == "Alex" and data.identity.email is None
    assert data.identity.driving_license is True
    assert data.headline.years_of_experience == 2.5
    assert (data.hard_skills[0].years, data.hard_skills[0].level) == (3.0, None)
    assert data.interests == ["Échecs"]


def test_chat_field_changes_are_typed_and_merged():
    from app.profile.llm_schema import FieldChange, field_updates

    profile = CandidateProfile()
    profile.job_search.locations = ["Lyon"]
    updates = field_updates(
        profile,
        [
            FieldChange(section="job_search", field="salary_min", value="38 000 €"),
            FieldChange(section="job_search", field="locations", value="Paris; Lyon"),
            FieldChange(section="identity", field="driving_license", value="oui"),
            FieldChange(section="identity", field="inconnu", value="x"),
        ],
    )
    assert updates == {
        "job_search": {"salary_min": 38000, "locations": ["Lyon", "Paris"]},
        "identity": {"driving_license": True},
    }
