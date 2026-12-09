"""The "What this document should cover" prompt: context, request and answer
parsing, with the model mocked."""

import json
from unittest.mock import MagicMock, patch

import pytest

from doc_management import coverage_prompt as cp

REQ = {
    "ref_id": "AI.AQ.GO.3",
    "name": "AI risk assessment",
    "description": "Assess the risks of AI applications before go-live.",
    "typical_evidence": "AI risk assessment procedure; risk register export",
    "questions": {
        "urn:q:1": {
            "type": "unique_choice",
            "text": "Is every AI use case assessed before go-live?",
            "choices": [{"urn": "urn:c:1", "value": "Yes"}, {"urn": "urn:c:2", "value": "No"}],
        },
        "urn:q:2": {"type": "text", "text": "Who accepts residual risk?"},
    },
    "template": ["Purpose", {"title": "Risk levels", "description": "who accepts each"}],
    "template_name": "Procedure",
}


def test_context_has_all_four_sources():
    text = cp.build_context([REQ])
    assert "## REQUIREMENT AI.AQ.GO.3: AI risk assessment" in text
    assert "DESCRIPTION:\nAssess the risks" in text
    assert "TYPICAL EVIDENCE:\nAI risk assessment procedure" in text
    assert "- Is every AI use case assessed before go-live? (answers: Yes / No)" in text
    assert "- Who accepts residual risk?" in text
    assert "TEMPLATE (Procedure):\n- Purpose\n- Risk levels: who accepts each" in text


def test_missing_sources_are_marked_none():
    text = cp.build_context([{"ref_id": "R1", "name": "Req", "questions": None}])
    assert text.count("(none)") == 4


def test_list_questions_are_read_too():
    text = cp.build_context([{"ref_id": "R1", "questions": ["Is there a policy?"]}])
    assert "- Is there a policy?" in text


def test_request_asks_for_both_languages_and_limit():
    req = cp.build_request([REQ], locale="ar")
    assert '"text_en" in English and "text_ar"' in req["system_prompt"]
    assert f"At most {cp.MAX_ITEMS_PER_REQUIREMENT} items" in req["system_prompt"]
    assert req["schema"] is cp.RESPONSE_SCHEMA


def test_request_needs_a_requirement():
    with pytest.raises(cp.CoveragePromptError):
        cp.build_request([])


def test_parse_keeps_known_refs_and_caps_items():
    items = [{"ref_id": "AI.AQ.GO.3", "text": f"Item {i}", "source": "question"} for i in range(9)]
    items += [
        {"ref_id": "OTHER", "text": "Not asked for", "source": "description"},
        {"ref_id": "AI.AQ.GO.3", "text": " ", "source": "description"},
    ]
    out = cp.parse_items(json.dumps({"items": items}), [REQ])
    assert len(out) == cp.MAX_ITEMS_PER_REQUIREMENT
    assert out[0] == {
        "refId": "AI.AQ.GO.3", "text": {"en": "Item 0", "ar": "Item 0"}, "source": "question"
    }


def test_parse_rejects_unreadable_answer():
    with pytest.raises(cp.CoveragePromptError):
        cp.parse_items("not json", [REQ])


def test_generate_calls_the_model_with_the_request():
    llm = MagicMock()
    llm.generate.return_value = json.dumps(
        {"items": [{"ref_id": "AI.AQ.GO.3", "text_en": "A documented method", "text_ar": "طريقة موثقة", "source": "description"}]}
    )
    with patch.object(cp, "get_llm_strict", return_value=llm):
        out = cp.generate_checklist([REQ])
    assert out == [
        {"refId": "AI.AQ.GO.3", "text": {"en": "A documented method", "ar": "طريقة موثقة"}, "source": "description"}
    ]
    kwargs = llm.generate.call_args.kwargs
    assert kwargs["schema"] is cp.RESPONSE_SCHEMA
    assert "QUESTIONS:" in kwargs["context"]


# --------------------------------------------------------------------------- #
# The endpoint
# --------------------------------------------------------------------------- #

URL = "/api/document-containers/coverage/"


@pytest.fixture
def endpoint(db):
    from knox.models import AuthToken
    from rest_framework.test import APIClient

    from core.models import ComplianceAssessment, Framework, Perimeter, RequirementNode
    from core.startup import startup
    from doc_management.models import DocumentTemplate
    from iam.models import Folder, User, UserGroup, UserGroupCodename

    startup(sender=None)
    domain = Folder.objects.create(
        name="Cover", parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )
    Folder.create_default_ug_and_ra(domain)
    fw = Framework.objects.create(name="fw", folder=domain)
    node = RequirementNode.objects.create(
        urn="urn:test:fw:r1", ref_id="R1", name="Chair", description="A senior chair.",
        typical_evidence="Appointment decision", framework=fw, assessable=True,
        folder=domain, questions={"urn:test:fw:r1:question:1": {"type": "text", "text": "Who chairs?"}},
    )
    template = DocumentTemplate.objects.create(
        ref_id="t", locale="en", name="T", content="# T\n\n## Appointment\n",
        document_type="procedure", folder=Folder.get_root_folder(),
    )
    template.requirements.add(node)
    audit = ComplianceAssessment.objects.create(
        name="A", framework=fw, perimeter=Perimeter.objects.create(name="P", folder=domain)
    )
    audit.create_requirement_assessments()
    ra = audit.requirement_assessments.get()

    def client(user):
        c = APIClient()
        _, token = AuthToken.objects.create(user=user)
        c.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        return c

    reader = User.objects.create_user("reader@cover.test")
    reader.user_groups.add(UserGroup.objects.get(name=str(UserGroupCodename.READER), folder=domain))
    return {
        "ra": ra,
        "reader": client(reader),
        "outsider": client(User.objects.create_user("out@cover.test")),
    }


def test_endpoint_sends_all_four_sources(endpoint):
    llm = MagicMock()
    llm.generate.return_value = json.dumps(
        {"items": [{"ref_id": "R1", "text_en": "Who chairs, and since when", "text_ar": "من يرأس ومنذ متى", "source": "question"}]}
    )
    with patch.object(cp, "get_llm_strict", return_value=llm):
        res = endpoint["reader"].post(
            URL, {"requirement_assessments": [str(endpoint["ra"].id)], "locale": "ar"}, format="json"
        )
    assert res.status_code == 200, res.content
    assert res.json()["items"] == [
        {"refId": "R1", "text": "من يرأس ومنذ متى", "source": "question"}
    ]
    kwargs = llm.generate.call_args.kwargs
    for part in ("A senior chair.", "Appointment decision", "Who chairs?", "- Appointment"):
        assert part in kwargs["context"]


def test_endpoint_hides_unreadable_assessments(endpoint):
    res = endpoint["outsider"].post(
        URL, {"requirement_assessments": [str(endpoint["ra"].id)]}, format="json"
    )
    assert res.status_code == 404


def test_endpoint_needs_ids(endpoint):
    res = endpoint["reader"].post(URL, {"requirement_assessments": []}, format="json")
    assert res.status_code == 400


def _answer(en, ar="من يرأس"):
    llm = MagicMock()
    llm.generate.return_value = json.dumps(
        {"items": [{"ref_id": "R1", "text_en": en, "text_ar": ar, "source": "description"}]}
    )
    return llm


def _post(endpoint, locale="en"):
    return endpoint["reader"].post(
        URL, {"requirement_assessments": [str(endpoint["ra"].id)], "locale": locale}, format="json"
    )


def test_checklist_is_generated_once_and_stored(endpoint):
    from doc_management.models import RequirementCoverageChecklist

    llm = _answer("Who chairs")
    with patch.object(cp, "get_llm_strict", return_value=llm):
        first = _post(endpoint)
        second = _post(endpoint)
    assert llm.generate.call_count == 1
    assert first.json()["generated"] == ["R1"]
    assert second.json()["generated"] == []
    assert second.json()["items"] == first.json()["items"]
    stored = RequirementCoverageChecklist.objects.get(requirement=endpoint["ra"].requirement)
    assert stored.items == {
        "en": [{"text": "Who chairs", "source": "description"}],
        "ar": [{"text": "من يرأس", "source": "description"}],
    }


def test_both_languages_come_from_one_call(endpoint):
    llm = _answer("Who chairs", "من يرأس")
    with patch.object(cp, "get_llm_strict", return_value=llm):
        en = _post(endpoint, "en")
        ar = _post(endpoint, "ar")
        fr = _post(endpoint, "fr")
    assert llm.generate.call_count == 1
    assert en.json()["items"][0]["text"] == "Who chairs"
    assert ar.json()["items"][0]["text"] == "من يرأس"
    assert fr.json()["items"][0]["text"] == "Who chairs"


def test_empty_answer_is_not_stored(endpoint):
    from doc_management.models import RequirementCoverageChecklist

    llm = MagicMock()
    llm.generate.return_value = json.dumps({"items": []})
    with patch.object(cp, "get_llm_strict", return_value=llm):
        res = _post(endpoint)
    assert res.json() == {"items": [], "generated": [], "missing": ["R1"]}
    assert not RequirementCoverageChecklist.objects.exists()


def test_stored_only_never_asks_the_ai(endpoint):
    llm = _answer("Who chairs")
    with patch.object(cp, "get_llm_strict", return_value=llm):
        res = endpoint["reader"].post(
            URL,
            {"requirement_assessments": [str(endpoint["ra"].id)], "stored_only": True},
            format="json",
        )
        assert res.json() == {"items": [], "generated": [], "missing": ["R1"]}
        assert llm.generate.call_count == 0
        _post(endpoint)  # writes and stores it
        res = endpoint["reader"].post(
            URL,
            {"requirement_assessments": [str(endpoint["ra"].id)], "stored_only": True},
            format="json",
        )
    assert llm.generate.call_count == 1
    assert res.json()["missing"] == []
    assert res.json()["items"][0]["text"] == "Who chairs"
