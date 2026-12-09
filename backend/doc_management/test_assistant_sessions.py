"""Assistant sessions and the document's library: saved while drafting,
attached to the document when it is saved, readable by whoever can see it,
written only by their author."""

from datetime import timedelta

import pytest
from django.utils import timezone
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.startup import startup
from doc_management import assistant_sessions as sessions_lib
from doc_management.models import (
    AssistantMessage,
    AssistantSession,
    DocumentContainer,
    DocumentSource,
)
from iam.models import Folder, User, UserGroup, UserGroupCodename

URL = "/api/document-containers/assistant-sessions/"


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

    def admin(email):
        user = User.objects.create_user(email)
        user.user_groups.add(
            UserGroup.objects.get(name="BI-UG-ADM", folder=Folder.get_root_folder())
        )
        return user

    reader = User.objects.create_user("reader@sessions.test")
    reader.user_groups.add(
        UserGroup.objects.get(name=str(UserGroupCodename.READER), folder=domain)
    )
    author, other = admin("author@sessions.test"), admin("other@sessions.test")
    return {
        "domain": domain,
        "author_user": author,
        "author": _client(author),
        "other": _client(other),
        "reader": _client(reader),
        "container": DocumentContainer.objects.create(name="AI policy", folder=domain),
    }


def _start(setup, client=None):
    res = (client or setup["author"]).post(
        URL,
        {"folder": str(setup["domain"].id), "title": "Drafting the policy", "locale": "ar"},
        format="json",
    )
    assert res.status_code == 201, res.content
    return res.json()


class TestSessions:
    def test_start_and_append_messages_in_order(self, setup):
        session = _start(setup)
        assert session["container"] is None and session["status"] == "active"
        res = setup["author"].post(
            f"{URL}{session['id']}/messages/",
            {
                "messages": [
                    {"role": "user", "content": "Write a draft."},
                    {
                        "role": "assistant",
                        "content": "Draft written.",
                        "steps": [{"text": "Wrote 4 sections", "state": "done"}],
                    },
                    {"role": "user", "content": "Delete the last section"},
                    {
                        "role": "assistant",
                        "content": "Removed it.",
                        "edit": {"previous": "# Old", "undone": False},
                    },
                ]
            },
            format="json",
        )
        assert res.status_code == 201, res.content
        assert [m["kind"] for m in res.json()] == ["chat", "task", "chat", "edit"]

        listed = setup["author"].get(URL, {"folder": str(setup["domain"].id)}).json()
        assert len(listed) == 1
        messages = listed[0]["messages"]
        assert [m["content"] for m in messages][0] == "Write a draft."
        assert messages[1]["steps"] == [{"text": "Wrote 4 sections", "state": "done"}]
        assert messages[3]["edit"] == {"previous": "# Old", "undone": False}

    def test_a_replys_library_sources_are_kept(self, setup):
        session = _start(setup)
        [msg] = setup["author"].post(
            f"{URL}{session['id']}/messages/",
            {"messages": [{"role": "assistant", "content": "The chair holds meetings.", "sources": ["Charter"]}]},
            format="json",
        ).json()
        assert msg["sources"] == ["Charter"]
        listed = setup["author"].get(URL, {"folder": str(setup["domain"].id)}).json()
        assert listed[0]["messages"][0]["sources"] == ["Charter"]

    def test_undo_is_recorded(self, setup):
        session = _start(setup)
        [msg] = setup["author"].post(
            f"{URL}{session['id']}/messages/",
            {"messages": [{"role": "assistant", "content": "Done.", "edit": {"previous": "# A"}}]},
            format="json",
        ).json()
        res = setup["author"].patch(
            f"{URL}{session['id']}/messages/{msg['id']}/", {"undone": True}, format="json"
        )
        assert res.status_code == 200
        assert AssistantMessage.objects.get(id=msg["id"]).undone is True

    def test_new_session_archives_the_old_one(self, setup):
        session = _start(setup)
        res = setup["author"].patch(
            f"{URL}{session['id']}/", {"status": "archived"}, format="json"
        )
        assert res.status_code == 200
        assert AssistantSession.objects.get(id=session["id"]).status == "archived"

    def test_outline_is_stored_on_the_session(self, setup):
        session = _start(setup)
        outline = [
            {
                "title": "Purpose and scope",
                "purpose": "AI governance charter",
                "origin": "template",
                "ref_ids": ["AI.AQ.GO.3"],
                "sources": ["Risk matrix 5x5"],
            },
            {"title": "Risk levels", "origin": "made-up", "sources": []},
            {"title": "  ", "purpose": "dropped: no title"},
        ]
        res = setup["author"].patch(
            f"{URL}{session['id']}/", {"outline": outline}, format="json"
        )
        assert res.status_code == 200, res.content
        saved = AssistantSession.objects.get(id=session["id"]).outline
        assert [s["title"] for s in saved] == ["Purpose and scope", "Risk levels"]
        assert saved[0]["sources"] == ["Risk matrix 5x5"]
        assert saved[1]["origin"] == "requirement"
        # Each session keeps its own outline.
        other = _start(setup)
        assert AssistantSession.objects.get(id=other["id"]).outline == []
        res = setup["author"].patch(
            f"{URL}{session['id']}/", {"outline": "not a list"}, format="json"
        )
        assert res.status_code == 400

    def test_rejects_bad_messages(self, setup):
        session = _start(setup)
        for bad in ([], [{"role": "system", "content": "x"}], [{"role": "user", "content": " "}]):
            res = setup["author"].post(
                f"{URL}{session['id']}/messages/", {"messages": bad}, format="json"
            )
            assert res.status_code == 400

    def test_unattached_sessions_are_private_to_their_author(self, setup):
        session = _start(setup)
        assert setup["other"].get(URL, {"folder": str(setup["domain"].id)}).json() == []
        res = setup["other"].post(
            f"{URL}{session['id']}/messages/",
            {"messages": [{"role": "user", "content": "hi"}]},
            format="json",
        )
        assert res.status_code == 404

    def test_reader_cannot_start_a_session(self, setup):
        res = setup["reader"].post(URL, {"folder": str(setup["domain"].id)}, format="json")
        assert res.status_code == 403


class TestSaveAttachesSessionsAndLibrary:
    def _save(self, setup, session_ids, sources):
        container = setup["container"]
        return setup["author"].post(
            f"/api/document-containers/{container.id}/draft-context/",
            {
                "blueprint": "",
                "coverage_items": [],
                "assistant_sessions": session_ids,
                "sources": sources,
            },
            format="json",
        )

    def test_attached_sessions_are_readable_by_the_documents_readers(self, setup):
        first, second = _start(setup), _start(setup)
        res = self._save(setup, [first["id"], second["id"]], [])
        assert res.status_code == 200, res.content
        sessions = AssistantSession.objects.filter(container=setup["container"])
        assert sessions.count() == 2
        # One active session per author and document: the newest.
        assert sessions.filter(status="active").count() == 1

        listed = setup["reader"].get(URL, {"container": str(setup["container"].id)})
        assert listed.status_code == 200
        assert len(listed.json()) == 2
        # Read, not write.
        res = setup["reader"].post(
            f"{URL}{first['id']}/messages/",
            {"messages": [{"role": "user", "content": "hi"}]},
            format="json",
        )
        assert res.status_code == 404

    def test_someone_elses_session_is_not_attached(self, setup):
        foreign = _start(setup, setup["other"])
        self._save(setup, [foreign["id"]], [])
        assert AssistantSession.objects.get(id=foreign["id"]).container is None

    def test_library_is_saved_with_the_document_and_shared(self, setup):
        evidence_id = "11111111-1111-1111-1111-111111111111"
        res = self._save(
            setup,
            [],
            [
                {"kind": "evidence", "name": "Risk register", "object_id": evidence_id},
                {"kind": "evidence", "name": "Duplicate", "object_id": evidence_id},
                {
                    "kind": "upload",
                    "name": "Appetite.pdf",
                    "text": "[page 1]\nHigh: committee",
                    "pages": 1,
                },
                {"kind": "guidance", "name": "Evidence guidance", "always_on": True},
                {"kind": "unknown", "name": "Dropped"},
            ],
        )
        assert res.status_code == 200, res.content
        assert [s["name"] for s in res.json()["sources"]] == [
            "Risk register",
            "Appetite.pdf",
            "Evidence guidance",
        ]
        # Saving again replaces the library.
        self._save(setup, [], [{"kind": "note", "name": "Only this"}])
        assert list(
            DocumentSource.objects.filter(container=setup["container"]).values_list(
                "name", flat=True
            )
        ) == ["Only this"]


class TestRetention:
    def test_purges_old_archived_and_unattached_sessions(self, setup):
        old = timezone.now() - timedelta(days=sessions_lib.RETENTION_DAYS + 1)
        make = lambda **kw: AssistantSession.objects.create(
            folder=setup["domain"], created_by=setup["author_user"], **kw
        )
        unattached = make()
        archived = make(container=setup["container"], status="archived")
        kept = make(container=setup["container"])
        recent = make()
        AssistantSession.objects.filter(id__in=[unattached.id, archived.id, kept.id]).update(
            updated_at=old
        )
        sessions_lib.purge_old_sessions()
        remaining = set(AssistantSession.objects.values_list("id", flat=True))
        assert remaining == {kept.id, recent.id}


DRAFT = "22222222-2222-2222-2222-222222222222"
LIBRARY_URL = f"/api/document-containers/drafts/{DRAFT}/library/"


class TestDraftLibrary:
    def _put(self, setup, sources, client=None):
        return (client or setup["author"]).put(
            LIBRARY_URL,
            {"folder": str(setup["domain"].id), "sources": sources},
            format="json",
        )

    def test_unsaved_draft_has_no_library(self, setup):
        res = setup["author"].get(LIBRARY_URL)
        assert res.status_code == 200
        assert res.json() == {"library_saved": False, "sources": []}

    def test_adds_and_removals_are_saved_and_read_back(self, setup):
        evidence = "33333333-3333-3333-3333-333333333333"
        self._put(
            setup,
            [
                {"key": f"evidence:{evidence}", "kind": "evidence", "name": "Register", "object_id": evidence},
                {"key": "upload:a.pdf:1:1", "kind": "upload", "name": "a.pdf", "text": "[page 1]\nx", "pages": 1},
            ],
        )
        # The evidence is removed.
        res = self._put(setup, [{"key": "upload:a.pdf:1:1", "kind": "upload", "name": "a.pdf", "text": "x"}])
        assert res.status_code == 200, res.content
        body = setup["author"].get(LIBRARY_URL).json()
        assert body["library_saved"] is True
        assert [(s["key"], s["name"]) for s in body["sources"]] == [("upload:a.pdf:1:1", "a.pdf")]

    def test_saved_empty_library_stays_empty(self, setup):
        self._put(setup, [])
        assert setup["author"].get(LIBRARY_URL).json() == {"library_saved": True, "sources": []}

    def test_draft_is_private_to_its_author(self, setup):
        self._put(setup, [{"kind": "note", "name": "Mine"}])
        assert setup["other"].get(LIBRARY_URL).json() == {"library_saved": False, "sources": []}
        res = self._put(setup, [{"kind": "note", "name": "Theirs"}], client=setup["other"])
        assert res.status_code == 400

    def test_reader_cannot_save_a_library(self, setup):
        res = self._put(setup, [], client=setup["reader"])
        assert res.status_code == 403

    def test_saving_the_document_takes_the_draft_with_it(self, setup):
        self._put(setup, [{"key": "note:1", "kind": "note", "name": "Kept"}])
        session = setup["author"].post(
            URL, {"folder": str(setup["domain"].id), "workspace": DRAFT}, format="json"
        ).json()
        container = setup["container"]
        res = setup["author"].post(
            f"/api/document-containers/{container.id}/draft-context/",
            {"blueprint": "", "coverage_items": [], "workspace": DRAFT},
            format="json",
        )
        assert res.status_code == 200, res.content
        assert [s["name"] for s in res.json()["sources"]] == ["Kept"]
        assert AssistantSession.objects.get(id=session["id"]).container_id == container.id


STATE_URL = f"/api/document-containers/drafts/{DRAFT}/state/"


class TestDraftState:
    def _put(self, setup, state, client=None):
        return (client or setup["author"]).put(
            STATE_URL, {"folder": str(setup["domain"].id), "state": state}, format="json"
        )

    def test_new_draft_has_no_state(self, setup):
        assert setup["author"].get(STATE_URL).json() == {"state": {}, "session": None}

    def test_draft_comes_back_with_its_session(self, setup):
        state = {"name": "Cloud policy", "drafts": {"ar": "# سياسة", "en": ""}, "showBrief": False}
        assert self._put(setup, state).status_code == 200
        session = setup["author"].post(
            URL, {"folder": str(setup["domain"].id), "workspace": DRAFT}, format="json"
        ).json()
        setup["author"].patch(
            f"{URL}{session['id']}/", {"outline": [{"title": "Scope"}]}, format="json"
        )
        setup["author"].post(
            f"{URL}{session['id']}/messages/",
            {"messages": [{"role": "user", "content": "Write a draft."}]},
            format="json",
        )
        body = setup["author"].get(STATE_URL).json()
        assert body["state"] == state
        assert body["session"]["id"] == session["id"]
        assert body["session"]["outline"][0]["title"] == "Scope"
        assert [m["content"] for m in body["session"]["messages"]] == ["Write a draft."]

    def test_state_is_private_and_bounded(self, setup):
        self._put(setup, {"name": "Mine"})
        assert setup["other"].get(STATE_URL).json() == {"state": {}, "session": None}
        assert self._put(setup, {"name": "x"}, client=setup["other"]).status_code == 400
        assert self._put(setup, "not an object").status_code == 400
        too_big = {"drafts": {"en": "x" * 600_000}}
        assert self._put(setup, too_big).status_code == 400

    def test_state_is_kept_once_the_draft_document_exists(self, setup):
        # The document is created while drafting; the page still keeps its state.
        self._put(setup, {"name": "Before save"})
        setup["author"].post(
            f"/api/document-containers/{setup['container'].id}/draft-context/",
            {"blueprint": "", "coverage_items": [], "workspace": DRAFT},
            format="json",
        )
        assert self._put(setup, {"name": "After"}).status_code == 200
        assert setup["author"].get(STATE_URL).json()["state"]["name"] == "After"


class TestSessionScope:
    def _create(self, setup, **extra):
        return setup["author"].post(
            URL,
            {"folder": str(setup["domain"].id), "workspace": DRAFT, "title": "Wording pass", **extra},
            format="json",
        )

    def test_a_session_sees_the_whole_library_unless_scoped(self, setup):
        whole = self._create(setup)
        assert whole.status_code == 201 and whole.json()["scope"] is None
        scoped = self._create(setup, scope=["upload:charter", "evidence:1", "upload:charter"])
        assert scoped.json()["scope"] == ["upload:charter", "evidence:1"]
        assert self._create(setup, scope="all").status_code == 400

    def test_a_new_session_carries_a_summary_of_an_earlier_one(self, setup):
        from unittest.mock import patch

        first = self._create(setup).json()
        setup["author"].post(
            f"{URL}{first['id']}/messages/",
            {"messages": [
                {"role": "user", "content": "Use the charter for section 2."},
                {"role": "assistant", "content": "Wrote section 2 from the charter."},
            ]},
            format="json",
        )
        llm = patch("doc_management.assist.get_llm_strict")
        with llm as get:
            get.return_value.generate.return_value = "- Section 2 written from the charter."
            second = self._create(setup, carry_from=first["id"]).json()
        assert second["summary"] == "- Section 2 written from the charter."
        prompt = get.return_value.generate.call_args.args[0]
        assert "Use the charter for section 2." in prompt

    def test_without_the_model_the_last_exchanges_are_kept(self, setup):
        from unittest.mock import patch

        first = self._create(setup).json()
        setup["author"].post(
            f"{URL}{first['id']}/messages/",
            {"messages": [{"role": "user", "content": "Keep it formal."}]},
            format="json",
        )
        with patch("doc_management.assist.get_llm_strict", side_effect=RuntimeError):
            second = self._create(setup, carry_from=first["id"]).json()
        assert "Keep it formal." in second["summary"]

    def test_someone_elses_session_is_not_carried(self, setup):
        first = self._create(setup).json()
        res = setup["other"].post(
            URL,
            {"folder": str(setup["domain"].id), "carry_from": first["id"]},
            format="json",
        )
        assert res.status_code == 201 and res.json()["summary"] == ""
