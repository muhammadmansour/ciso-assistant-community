"""The drafting assistant endpoint: AI availability, chat and translation, with
the model client mocked so no test reaches Gemini."""

import json
from unittest.mock import MagicMock, patch

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from automation.workflows.ai_provider import NoLLMAvailable
from core.startup import startup
from doc_management import assist
from iam.models import Folder, User, UserGroup, UserGroupCodename

URL = "/api/document-containers/assist/"


def _client(user):
    client = APIClient()
    _, token = AuthToken.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return client


@pytest.fixture
def setup(db):
    startup(sender=None)
    domain = Folder.objects.create(
        name="Drafting",
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )
    Folder.create_default_ug_and_ra(domain)

    def member(email, codename):
        user = User.objects.create_user(email)
        user.user_groups.add(UserGroup.objects.get(name=str(codename), folder=domain))
        return _client(user)

    # Only administrators hold add_documentcontainer among the built-in roles.
    admin = User.objects.create_user("editor@assist.test")
    admin.user_groups.add(
        UserGroup.objects.get(name="BI-UG-ADM", folder=Folder.get_root_folder())
    )

    return {
        "domain": domain,
        "editor": _client(admin),
        "reader": member("reader@assist.test", UserGroupCodename.READER),
    }


def _fake_llm(reply="ok"):
    llm = MagicMock()
    llm.generate.return_value = reply
    return patch.object(assist, "get_llm_strict", return_value=llm), llm


class TestAssistLibrary:
    def test_context_lists_requirements_checklist_and_draft(self):
        text = assist.build_context(
            {
                "title": "AI risk procedure",
                "brief": "Assess AI risks before go-live",
                "requirements": [
                    {"ref_id": "AI.1", "name": "Risk", "description": "Assess"}
                ],
                "checklist": ["A documented method"],
                "library": ["Evidence: register export"],
                "draft": "# Draft",
            }
        )
        assert "AI.1 Risk: Assess" in text
        assert "- A documented method" in text
        assert "- Evidence: register export" in text
        assert text.endswith("# Draft")

    def test_context_ignores_malformed_input(self):
        assert assist.build_context("not a dict") == ""
        assert assist.build_context({"requirements": ["x"], "checklist": "x"}) == ""

    def test_chat_needs_a_user_message_last(self):
        with pytest.raises(assist.AssistInputError):
            assist.chat([{"role": "assistant", "content": "hi"}], {})
        with pytest.raises(assist.AssistInputError):
            assist.chat([], {})

    def test_chat_keeps_only_recent_messages(self):
        patcher, llm = _fake_llm("answer")
        messages = [
            {"role": "user", "content": f"message {i}"}
            for i in range(assist.MAX_MESSAGES + 5)
        ]
        with patcher:
            assert assist.chat(messages, {}) == {"reply": "answer", "draft": None, "sources": []}
        prompt = llm.generate.call_args.args[0]
        assert "message 0\n" not in prompt
        assert f"message {assist.MAX_MESSAGES + 4}" in prompt

    def test_chat_returns_the_edited_draft(self):
        answer = json.dumps(
            {"action": "edit", "reply": "Removed the last section.", "draft": "```markdown\n# Title\n```"}
        )
        patcher, llm = _fake_llm(answer)
        messages = [{"role": "user", "content": "Delete the last section"}]
        with patcher:
            result = assist.chat(messages, {"draft": "# Title\n\n## Last"})
        # A removal needs no source.
        assert result == {"reply": "Removed the last section.", "draft": "# Title", "sources": []}
        assert llm.generate.call_args.kwargs["schema"] == assist.CHAT_SCHEMA

    def test_chat_edit_budget_fits_an_arabic_draft(self):
        # 2,300 Arabic characters is about 400 words: the old words-based
        # budget (~2,000 tokens) was too small to send the draft back.
        draft = "# عنوان\n\n" + ("تنشئ الإدارة العليا لجنة توجيهية " * 70)
        answer = json.dumps({"action": "edit", "reply": "تمت الإضافة.", "draft": draft + "\n\n## الختام"})
        patcher, llm = _fake_llm(answer)
        messages = [{"role": "user", "content": "أضف قسماً في ختام الوثيقة"}]
        with patcher:
            assist.chat(messages, {"draft": draft})
        assert llm.generate.call_args.kwargs["max_output_tokens"] >= len(draft) // 2 + 3000

    def test_chat_retries_once_with_more_room_when_cut_off(self):
        from automation.workflows.ai_provider import TruncatedCompletion

        patcher, llm = _fake_llm("")
        llm.generate.side_effect = [
            TruncatedCompletion("cut"),
            json.dumps({"action": "edit", "reply": "Added.", "draft": "# T\n\n## End", "sources": ["Charter"]}),
        ]
        messages = [{"role": "user", "content": "Add a closing section"}]
        with patcher:
            result = assist.chat(messages, {"draft": "# T", "library": ["Documents: Charter — End."]})
        assert result["draft"] == "# T\n\n## End"
        first, second = (c.kwargs["max_output_tokens"] for c in llm.generate.call_args_list)
        assert second == first * 2

    LIBRARY = [
        "Documents: IT Governance Steering Committee charter — The chair holds the meetings.",
        "Evidence: Minutes Q3",
    ]

    def test_chat_refuses_an_addition_no_library_item_backs(self):
        # The user gives the facts themselves: still not a source.
        answer = json.dumps(
            {"action": "edit", "reply": "أضفت أدوار الرئيس.", "draft": "# T\n\n## الرئيس\n\nيعقد الاجتماعات.", "sources": []}
        )
        patcher, _ = _fake_llm(answer)
        messages = [{"role": "user", "content": "اضف أدوار الرئيس: يعقد الاجتماعات"}]
        with patcher:
            result = assist.chat(messages, {"draft": "# T", "library": self.LIBRARY})
        assert result == {"reply": assist.NO_SOURCE_REPLY["ar"], "draft": None, "sources": []}

    def test_chat_refuses_a_source_that_is_not_in_the_library(self):
        answer = json.dumps({"action": "edit", "reply": "Added.", "draft": "# T\n\nNew.", "sources": ["Some memo"]})
        patcher, _ = _fake_llm(answer)
        with patcher:
            result = assist.chat([{"role": "user", "content": "Add it"}], {"draft": "# T", "library": self.LIBRARY})
        assert result["draft"] is None
        assert result["reply"] == assist.NO_SOURCE_REPLY["en"]

    def test_chat_keeps_a_sourced_edit_with_the_library_names(self):
        answer = json.dumps(
            {
                "action": "edit",
                "reply": "Added the chair's duties.",
                "draft": "# T\n\nThe chair holds the meetings.",
                "sources": ["it governance steering committee charter"],
            }
        )
        patcher, llm = _fake_llm(answer)
        with patcher:
            result = assist.chat([{"role": "user", "content": "Add it"}], {"draft": "# T", "library": self.LIBRARY})
        assert result["draft"] == "# T\n\nThe chair holds the meetings."
        assert result["sources"] == ["IT Governance Steering Committee charter"]
        assert "NOT a source" in llm.generate.call_args.kwargs["system_prompt"]

    def test_a_question_never_changes_the_draft(self):
        # "Are you sure?" came back with a rewritten draft and a real source.
        answer = json.dumps(
            {
                "action": "answer",
                "reply": "نعم، أنا متأكد.",
                "draft": "# T\n\nThe chair holds the meetings.",
                "sources": ["IT Governance Steering Committee charter"],
            }
        )
        patcher, _ = _fake_llm(answer)
        with patcher:
            result = assist.chat([{"role": "user", "content": "متأكد؟"}], {"draft": "# T", "library": self.LIBRARY})
        assert result["draft"] is None
        assert result["reply"] == "نعم، أنا متأكد."

    def test_the_chat_never_translates_the_document(self):
        answer = json.dumps(
            {
                "action": "edit",
                "reply": "Translated.",
                "draft": "# السياسة\n\nتراجع اللجنة المخاطر.",
                "sources": ["IT Governance Steering Committee charter"],
            }
        )
        patcher, _ = _fake_llm(answer)
        with patcher:
            result = assist.chat(
                [{"role": "user", "content": "Translate it to Arabic"}],
                {"draft": "# Policy\n\nThe committee reviews the main risks every quarter.", "library": self.LIBRARY},
            )
        assert result["draft"] is None
        assert "Translate to other languages" in result["reply"]

    def test_a_draft_without_an_action_is_ignored(self):
        answer = json.dumps({"reply": "Sure.", "draft": "# T\n\nNew."})
        patcher, _ = _fake_llm(answer)
        with patcher:
            assert assist.chat([{"role": "user", "content": "Why?"}], {"draft": "# T"})["draft"] is None

    def test_an_unchanged_draft_is_not_an_edit(self):
        answer = json.dumps({"action": "edit", "reply": "Done.", "draft": "# T\n\n\nText.  ", "sources": []})
        patcher, _ = _fake_llm(answer)
        with patcher:
            result = assist.chat([{"role": "user", "content": "Tidy it"}], {"draft": "# T\n\nText."})
        assert result["draft"] is None

    def test_chat_never_replaces_a_draft_it_could_not_read_whole(self):
        answer = json.dumps({"action": "edit", "reply": "Done.", "draft": "# Cut"})
        patcher, _ = _fake_llm(answer)
        long_draft = "x" * (assist.MAX_DRAFT_CHARS + 1)
        messages = [{"role": "user", "content": "Shorten it"}]
        with patcher:
            assert assist.chat(messages, {"draft": long_draft})["draft"] is None
        with patcher:
            assert assist.chat(messages, {"draft": ""})["draft"] is None

    def test_translate_rejects_unknown_language_and_empty_content(self):
        with pytest.raises(assist.AssistInputError):
            assist.translate("# Hello", "xx")
        with pytest.raises(assist.AssistInputError):
            assist.translate("   ", "ar")

    def test_translate_names_the_target_language(self):
        patcher, llm = _fake_llm("# مرحبا")
        with patcher:
            assert assist.translate("# Hello", "ar") == "# مرحبا"
        assert "Arabic" in llm.generate.call_args.kwargs["system_prompt"]


@pytest.mark.django_db
class TestAssistEndpoint:
    def test_get_reports_availability(self, setup):
        with patch(
            "automation.workflows.ai_provider.ai_available", return_value=False
        ):
            res = setup["reader"].get(URL)
        assert res.status_code == 200
        assert res.json() == {"available": False}

    def test_reader_cannot_use_the_assistant(self, setup):
        res = setup["reader"].post(
            URL,
            {
                "folder": str(setup["domain"].id),
                "mode": "chat",
                "messages": [{"role": "user", "content": "hi"}],
            },
            format="json",
        )
        assert res.status_code == 403

    def test_folder_is_required(self, setup):
        res = setup["editor"].post(URL, {"mode": "chat"}, format="json")
        assert res.status_code == 400

    def test_chat_returns_the_reply(self, setup):
        patcher, _ = _fake_llm("Here is a scope section.")
        with patcher:
            res = setup["editor"].post(
                URL,
                {
                    "folder": str(setup["domain"].id),
                    "mode": "chat",
                    "messages": [{"role": "user", "content": "Suggest a scope"}],
                    "context": {"brief": "AI risk procedure"},
                },
                format="json",
            )
        assert res.status_code == 200
        assert res.json() == {"reply": "Here is a scope section.", "sources": []}

    def test_translate_returns_content(self, setup):
        patcher, _ = _fake_llm("# مرحبا")
        with patcher:
            res = setup["editor"].post(
                URL,
                {
                    "folder": str(setup["domain"].id),
                    "mode": "translate",
                    "content": "# Hello",
                    "target_locale": "ar",
                },
                format="json",
            )
        assert res.status_code == 200
        assert res.json() == {"content": "# مرحبا"}

    def test_missing_ai_is_a_503(self, setup):
        with patch.object(
            assist, "get_llm_strict", side_effect=NoLLMAvailable("no key")
        ):
            res = setup["editor"].post(
                URL,
                {
                    "folder": str(setup["domain"].id),
                    "mode": "chat",
                    "messages": [{"role": "user", "content": "hi"}],
                },
                format="json",
            )
        assert res.status_code == 503

    def test_unknown_mode_is_a_400(self, setup):
        res = setup["editor"].post(
            URL,
            {"folder": str(setup["domain"].id), "mode": "summarize"},
            format="json",
        )
        assert res.status_code == 400


def test_library_items_keep_their_content_within_a_budget():
    long_item = "Uploads: Charter — " + "x" * 9000
    lines = assist._clip_library([long_item, "Evidences: Log — short"])
    assert len(lines[0]) == assist.MAX_LIBRARY_ITEM_CHARS
    assert lines[1] == "Evidences: Log — short"
    many = assist._clip_library(["y" * 5000] * 30)
    assert sum(map(len, many)) == assist.MAX_LIBRARY_CHARS
