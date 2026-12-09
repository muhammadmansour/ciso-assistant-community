"""Plan it (the proposed outline) and Write a draft, with the model mocked."""

import json
from unittest.mock import MagicMock, patch

import pytest

from doc_management import assist

CONTEXT = {
    "title": "Steering committee charter",
    "document_type": "charter",
    "requirements": [
        {
            "ref_id": "5-108-01",
            "name": "IT steering committee",
            "description": "Form a committee chaired by top management.",
            "typical_evidence": "Formation decision",
        }
    ],
    "checklist": ["Who chairs the committee"],
    "library": ["Applied control: Committee formation decision - signed 2024"],
}


def _llm(reply):
    llm = MagicMock()
    llm.generate.return_value = reply
    return patch.object(assist, "get_llm_strict", return_value=llm), llm


class TestOutline:
    def test_request_carries_template_and_language_only(self):
        req = assist.outline_request(
            CONTEXT,
            [{"title": "Membership", "description": "Chair and members"}],
            "ar",
        )
        assert "TEMPLATE SECTIONS:\n- Membership: Chair and members" in req["context"]
        assert "DEFAULT" not in req["context"]
        assert "default" not in req["system_prompt"].lower().replace("by default", "")
        assert "Typical evidence: Formation decision" in req["context"]
        assert "in Arabic" in req["system_prompt"]
        assert req["schema"] is assist.OUTLINE_SCHEMA

    def test_unknown_language_is_refused(self):
        with pytest.raises(assist.AssistInputError):
            assist.outline_request(CONTEXT, [], "xx")

    def test_invented_sources_and_codes_are_dropped(self):
        raw = json.dumps(
            {
                "sections": [
                    {
                        "title": "Membership",
                        "purpose": "Who sits on it",
                        "origin": "template",
                        "ref_ids": ["5-108-01", "9-9-9"],
                        "sources": ["Committee formation decision", "Made-up minutes"],
                    },
                    {"title": " ", "purpose": "", "origin": "requirement", "ref_ids": [], "sources": []},
                    {"title": "Review", "purpose": "", "origin": "weird", "ref_ids": [], "sources": []},
                ]
            }
        )
        out = assist.parse_outline(raw, CONTEXT)
        assert out == [
            {
                "title": "Membership",
                "purpose": "Who sits on it",
                "origin": "template",
                "ref_ids": ["5-108-01"],
                "sources": ["Committee formation decision"],
            },
            {"title": "Review", "purpose": "", "origin": "requirement", "ref_ids": [], "sources": []},
        ]

    def test_outline_calls_the_model_once(self):
        patcher, llm = _llm(
            json.dumps(
                {"sections": [{"title": "Purpose", "purpose": "p", "origin": "requirement", "ref_ids": [], "sources": []}]}
            )
        )
        with patcher:
            out = assist.outline(CONTEXT, [], "en")
        assert [s["title"] for s in out] == ["Purpose"]
        assert llm.generate.call_count == 1

    def test_empty_outline_is_an_error(self):
        patcher, _ = _llm(json.dumps({"sections": []}))
        with patcher, pytest.raises(assist.AssistInputError):
            assist.outline(CONTEXT, [], "en")


class TestDraft:
    SECTIONS = [
        {"title": "Membership", "purpose": "Who sits on it", "ref_ids": ["5-108-01"], "sources": []},
        {"title": "Purpose", "purpose": "", "ref_ids": [], "sources": ["Committee formation decision"]},
    ]

    def test_request_lists_the_outline_in_order(self):
        req = assist.draft_request(CONTEXT, self.SECTIONS, "en", "Plain words.", 600)
        assert (
            "OUTLINE:\n1. Membership: Who sits on it [requirements: 5-108-01] [sources: none]\n"
            "2. Purpose [sources: Committee formation decision]"
        ) in req["context"]
        assert "Style: Plain words." in req["system_prompt"]
        assert assist.PLACEHOLDER in req["system_prompt"]

    def test_text_never_names_sources_and_unsourced_sections_stay_empty(self):
        for locale in ("en", "ar"):
            prompt = assist.draft_request(CONTEXT, self.SECTIONS, locale)["system_prompt"]
            assert assist.NO_SOURCE_NAMES_RULE in prompt
            assert "<name>)" not in prompt
            assert 'sources are "none" stays empty' in prompt
        assert assist.NO_SOURCE_NAMES_RULE in assist.CHAT_SYSTEM_PROMPT

    def test_needs_sections(self):
        with pytest.raises(assist.AssistInputError):
            assist.draft_request(CONTEXT, [], "en")

    def test_fenced_answer_is_unwrapped(self):
        patcher, _ = _llm("```markdown\n# Charter\n\n## Membership\n```")
        with patcher:
            assert assist.draft(CONTEXT, self.SECTIONS) == "# Charter\n\n## Membership"


URL = "/api/document-containers/assist/"


@pytest.fixture
def editor(db):
    from knox.models import AuthToken
    from rest_framework.test import APIClient

    from core.startup import startup
    from iam.models import Folder, User, UserGroup

    startup(sender=None)
    domain = Folder.objects.create(
        name="Outline", parent_folder=Folder.get_root_folder(), content_type=Folder.ContentType.DOMAIN
    )
    Folder.create_default_ug_and_ra(domain)
    user = User.objects.create_user("outline@assist.test")
    user.user_groups.add(UserGroup.objects.get(name="BI-UG-ADM", folder=Folder.get_root_folder()))
    client = APIClient()
    _, token = AuthToken.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return client, str(domain.id)


def test_endpoint_outline_and_draft(editor):
    client, folder = editor
    patcher, _ = _llm(
        json.dumps(
            {"sections": [{"title": "Purpose", "purpose": "p", "origin": "requirement", "ref_ids": [], "sources": []}]}
        )
    )
    with patcher:
        res = client.post(
            URL, {"folder": folder, "mode": "outline", "context": CONTEXT, "locale": "en"}, format="json"
        )
    assert res.status_code == 200, res.content
    assert res.json()["sections"][0]["title"] == "Purpose"

    patcher, _ = _llm("# Charter\n\n## Purpose\nText")
    with patcher:
        res = client.post(
            URL,
            {"folder": folder, "mode": "draft", "context": CONTEXT, "sections": res.json()["sections"]},
            format="json",
        )
    assert res.status_code == 200, res.content
    assert res.json() == {"content": "# Charter\n\n## Purpose\nText"}
