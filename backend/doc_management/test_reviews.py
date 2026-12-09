"""Review as a reader: the AI's comments are kept with the draft, private to
its author, and each can be closed and reopened. The model is mocked."""

import json
from unittest.mock import MagicMock, patch

from doc_management import reviews as reviews_lib
from doc_management.test_assistant_sessions import setup  # noqa: F401  (fixture)

DRAFT_ID = "55555555-5555-5555-5555-555555555555"
URL = f"/api/document-containers/drafts/{DRAFT_ID}/reviews/"
DRAFT = "# Policy\n\n## Scope\n\nThe committee should review risks."

REPLY = json.dumps(
    {
        "summary": "Not yet at level 3.",
        "comments": [
            {"section": "Scope", "quote": "should review risks", "text": "Say who and how often.", "severity": "high"},
            {"section": "Scope", "quote": "words not in the draft", "text": "Name an owner.", "severity": "urgent"},
            {"section": "", "quote": "", "text": "", "severity": "low"},
        ],
    }
)


def _llm(reply=REPLY):
    llm = MagicMock()
    llm.generate.return_value = reply
    return patch.object(reviews_lib, "get_llm_strict", return_value=llm), llm


def _run(setup, role="assessor", client=None):  # noqa: F811
    patcher, llm = _llm()
    with patcher:
        res = (client or setup["author"]).post(
            URL,
            {"folder": str(setup["domain"].id), "role": role, "locale": "en", "context": {"draft": DRAFT}},
            format="json",
        )
    return res, llm


class TestPersonas:
    def test_every_reader_has_its_own_prompt(self):
        prompts = {key: reviews_lib.persona_prompt(key, "English") for key in reviews_lib.PERSONAS}
        assert len(set(prompts.values())) == len(prompts)
        dpo = prompts["dpo"]
        assert "PDPL" in dpo and "lawful basis" in dpo and "72 hours" in dpo
        assert "{" not in dpo  # every variable filled
        assert "IIA" in prompts["internal-auditor"]

    def test_the_page_offers_exactly_these_readers(self):
        from pathlib import Path

        page = (
            Path(__file__).resolve().parents[2]
            / "frontend/src/lib/components/EvidenceDraft/reviewRoles.ts"
        )
        if page.exists():
            text = page.read_text(encoding="utf-8")
            for key in reviews_lib.PERSONAS:
                assert f"key: '{key}'" in text


class TestParse:
    def test_quotes_must_be_in_the_draft_and_empty_comments_are_dropped(self):
        result = reviews_lib.parse_review(REPLY, DRAFT)
        assert result["summary"] == "Not yet at level 3."
        assert [c["quote"] for c in result["comments"]] == ["should review risks", ""]
        assert [c["severity"] for c in result["comments"]] == ["high", "medium"]
        assert all(c["status"] == "open" for c in result["comments"])

    def test_unreadable_answer_gives_no_comments(self):
        assert reviews_lib.parse_review("not json", DRAFT) == {"summary": "", "comments": []}


class TestEndpoints:
    def test_a_review_is_run_as_the_reader_and_kept(self, setup):  # noqa: F811
        res, llm = _run(setup, "dpo")
        assert res.status_code == 201, res.content
        body = res.json()
        assert body["role"] == "dpo" and body["open"] == 2
        assert "data protection officer" in llm.generate.call_args.kwargs["system_prompt"]
        assert "PDPL" in llm.generate.call_args.kwargs["system_prompt"]
        listed = setup["author"].get(URL).json()["reviews"]
        assert [r["id"] for r in listed] == [body["id"]]

    def test_comments_close_and_reopen(self, setup):  # noqa: F811
        review = _run(setup)[0].json()
        url = f"{URL}{review['id']}/"
        res = setup["author"].patch(url, {"comment": "c1", "status": "closed"}, format="json")
        assert res.status_code == 200 and res.json()["open"] == 1
        res = setup["author"].patch(url, {"comment": "c1", "status": "open"}, format="json")
        assert res.json()["open"] == 2
        bad = setup["author"].patch(url, {"comment": "c9", "status": "closed"}, format="json")
        assert bad.status_code == 400

    def test_unknown_reader_and_empty_draft_are_refused(self, setup):  # noqa: F811
        assert _run(setup, "astrologer")[0].status_code == 400
        res = setup["author"].post(
            URL, {"folder": str(setup["domain"].id), "role": "assessor", "context": {"draft": " "}}, format="json"
        )
        assert res.status_code == 400

    def test_reviews_are_private_to_the_author(self, setup):  # noqa: F811
        review = _run(setup)[0].json()
        assert setup["other"].get(URL).json()["reviews"] == []
        res = setup["other"].patch(f"{URL}{review['id']}/", {"comment": "c1", "status": "closed"}, format="json")
        assert res.status_code == 404
        # Someone else cannot run a review on this draft either.
        assert _run(setup, client=setup["other"])[0].status_code == 400

    def test_a_reader_without_add_rights_cannot_run_one(self, setup):  # noqa: F811
        assert _run(setup, client=setup["reader"])[0].status_code == 403
