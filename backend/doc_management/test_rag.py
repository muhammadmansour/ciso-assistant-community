"""Retrieval for the drafting assistant through Gemini File Search: library
uploads indexed like evidence files, and the passages a request receives."""

from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from doc_management import assist, assistant_sessions as sessions_lib
from doc_management import library_files, rag
from doc_management.models import DocumentSource, DraftWorkspace, LibraryFile
from iam.models import Folder, User

LONG = "Access control policy. " * 400  # well over the short-source limit


@pytest.fixture(autouse=True)
def retrieval_on(monkeypatch):
    monkeypatch.setenv("DRAFT_RAG_ENABLED", "1")


@pytest.fixture
def draft(db):
    user = User.objects.create_user("rag@test.local")
    workspace = DraftWorkspace.objects.create(
        folder=Folder.get_root_folder(), created_by=user
    )
    library_file = LibraryFile.objects.create(
        file_hash="a" * 64,
        file_name="Access policy.pdf",
        uploaded_by=user,
        upload_status=LibraryFile.UploadStatus.INDEXED,
        gemini_document_id="fileSearchStores/s/documents/doc-1",
        gemini_document_ids=[
            "fileSearchStores/s/documents/doc-1",
            "fileSearchStores/s/documents/doc-2",
        ],
    )
    sessions_lib.replace_workspace_library(
        workspace,
        user,
        [
            {"key": "upload:policy", "kind": "upload", "name": "Access policy.pdf",
             "text": LONG, "pages": 12, "file": str(library_file.id)},
            {"key": "note:1", "kind": "note", "name": "Owner note",
             "text": "The owner is Sara."},
        ],
    )
    return user, workspace, library_file


def _context(workspace):
    return {
        "title": "Access control",
        "workspace": str(workspace.id),
        "library": [
            f"Upload: Access policy.pdf — {LONG[:4000]}",
            "Note: Owner note — The owner is Sara.",
            "Applied control: AC-1 Access review — Status: active",
        ],
        "library_keys": ["upload:policy", "note:1", "applied-control:x"],
    }


def _fake_search(monkeypatch, passages_for):
    """Replace the File Search call: passages_for(query, scopes) -> [(text, first, last)]."""
    calls = []

    def fake(query, scopes, top_k=rag.TOP_K):
        calls.append((query, [s.filter() for s in scopes]))
        return [
            rag.Passage(scopes[0], text, first, last)
            for text, first, last in passages_for(query, scopes)
        ]

    monkeypatch.setattr(rag, "file_search", fake)
    return calls


# --- library rows keep their File Search file ---------------------------------


def test_the_file_id_is_saved_and_returned(draft):
    user, workspace, library_file = draft
    row = workspace.sources.get(key="upload:policy")
    assert row.file_id == library_file.id
    payload = sessions_lib.library_payload(workspace)["sources"][0]
    assert payload["file"] == str(library_file.id)
    assert payload["file_status"] == "indexed"


def test_a_file_someone_else_uploaded_is_not_linked(draft):
    _, workspace, library_file = draft
    stranger = User.objects.create_user("stranger@test.local")
    other = DraftWorkspace.objects.create(
        folder=Folder.get_root_folder(), created_by=stranger
    )
    sessions_lib.replace_workspace_library(
        other, stranger,
        [{"key": "upload:x", "kind": "upload", "name": "x.pdf", "text": "x",
          "file": str(library_file.id)}],
    )
    assert other.sources.get().file_id is None


def test_the_link_survives_another_library_save(draft):
    user, workspace, library_file = draft
    sessions_lib.replace_workspace_library(
        workspace, user,
        [{"key": "upload:policy", "kind": "upload", "name": "Access policy.pdf",
          "text": LONG, "file": str(library_file.id)}],
    )
    assert workspace.sources.get().file_id == library_file.id


# --- uploading to File Search -------------------------------------------------


def test_every_upload_is_kept_and_indexed(draft, monkeypatch, settings, tmp_path):
    user, _, _ = draft
    settings.MEDIA_ROOT = tmp_path
    monkeypatch.setattr("core.gemini_file_search.GEMINI_ENABLED", True)
    queued = []
    monkeypatch.setattr("doc_management.tasks.upload_library_file", queued.append)

    upload = SimpleUploadedFile("Policy.pdf", b"%PDF-1.4 content")
    first = library_files.register_upload(upload, user)
    assert first.upload_status == LibraryFile.UploadStatus.PENDING
    assert first.stored_path and queued == [str(first.id)]

    again = library_files.register_upload(SimpleUploadedFile("Copy.pdf", b"%PDF-1.4 content"), user)
    # Uploaded again, even with the same content: indexed again.
    assert again.id != first.id and queued == [str(first.id), str(again.id)]


def test_no_file_search_means_no_index(draft, monkeypatch):
    user, _, _ = draft
    monkeypatch.setattr("core.gemini_file_search.GEMINI_ENABLED", False)
    assert library_files.register_upload(SimpleUploadedFile("a.pdf", b"x"), user) is None


def test_the_task_saves_the_document_ids_and_drops_the_copy(draft, monkeypatch, settings, tmp_path):
    user, _, _ = draft
    settings.MEDIA_ROOT = tmp_path
    monkeypatch.setattr("core.gemini_file_search.GEMINI_ENABLED", True)
    monkeypatch.setattr("doc_management.tasks.upload_library_file", lambda _id: None)
    library_file = library_files.register_upload(SimpleUploadedFile("P.pdf", b"%PDF data"), user)
    sent = {}

    class Client:
        store_name = "fileSearchStores/s"

        def upload_evidence_file_and_wait(self, path, name, custom_metadata=None):
            sent.update(name=name, metadata=custom_metadata)
            return {
                "status": "completed",
                "gemini_document_id": "fileSearchStores/s/documents/new",
                "gemini_document_ids": ["fileSearchStores/s/documents/new"],
                "gemini_store_id": "fileSearchStores/s",
                "chunk_count": 1,
            }

    monkeypatch.setattr("core.gemini_file_search.get_gemini_client", lambda: Client())
    stored = library_file.stored_path
    assert library_files.upload_to_file_search(library_file) == "indexed"
    library_file.refresh_from_db()
    assert library_file.is_indexed()
    assert library_file.gemini_document_id == "fileSearchStores/s/documents/new"
    assert sent["metadata"]["library_file_id"] == str(library_file.id)
    assert library_file.stored_path == ""
    assert not (tmp_path / stored).exists()


# --- the library a request receives ------------------------------------------


def test_an_indexed_long_upload_arrives_as_its_passages(draft, monkeypatch):
    user, workspace, library_file = draft
    calls = _fake_search(
        monkeypatch,
        lambda q, s: [("Access reviews are performed quarterly.", 10, 10)],
    )
    out = rag.augment_context(_context(workspace), user, ["who performs access reviews"])
    assert out["retrieved"] is True
    policy = out["library"][0]
    assert policy.startswith("Upload: Access policy.pdf")
    assert rag.PASSAGES_MARK in policy and "[page 10] Access reviews" in policy
    assert out["library"][1] == "Note: Owner note — The owner is Sara."
    assert out["library"][2] == "Applied control: AC-1 Access review — Status: active"
    assert calls == [("who performs access reviews", [f'library_file_id="{library_file.id}"'])]


def test_build_context_explains_passages(draft, monkeypatch):
    user, workspace, _ = draft
    _fake_search(monkeypatch, lambda q, s: [("Reviews are quarterly.", 3, 4)])
    text = assist.build_context(rag.augment_context(_context(workspace), user, ["reviews"]))
    assert "Relevant passages" in text and "[pages 3-4]" in text


def test_not_yet_indexed_keeps_the_page_text(draft, monkeypatch):
    user, workspace, library_file = draft
    library_file.upload_status = LibraryFile.UploadStatus.UPLOADING
    library_file.save()
    calls = _fake_search(monkeypatch, lambda q, s: [("x", 0, 0)])
    context = _context(workspace)
    assert rag.augment_context(context, user, ["reviews"]) is context
    assert calls == []


def test_nothing_found_keeps_the_page_text(draft, monkeypatch):
    user, workspace, _ = draft
    _fake_search(monkeypatch, lambda q, s: [])
    context = _context(workspace)
    assert rag.augment_context(context, user, ["reviews"]) is context


def test_someone_elses_draft_or_switched_off_changes_nothing(draft, monkeypatch):
    _, workspace, _ = draft
    calls = _fake_search(monkeypatch, lambda q, s: [("x", 0, 0)])
    context = _context(workspace)
    stranger = User.objects.create_user("other@test.local")
    assert rag.augment_context(context, stranger, ["reviews"]) is context
    monkeypatch.setenv("DRAFT_RAG_ENABLED", "0")
    assert rag.augment_context(context, draft[0], ["reviews"]) is context
    assert calls == []


def test_each_section_gets_its_own_search(draft, monkeypatch):
    user, workspace, _ = draft
    calls = _fake_search(monkeypatch, lambda q, s: [(f"About {q}.", 1, 1)])
    sections = [{"title": "Scope", "purpose": "what it covers"}, {"title": "Roles"}]
    out = rag.augment_context(
        _context(workspace), user, rag.section_queries(sections)
    )
    assert len(calls) == 2
    assert "About Scope what it covers." in out["library"][0]
    assert "About Roles." in out["library"][0]


def test_single_source_request_gets_the_relevant_part(draft, monkeypatch):
    user, workspace, _ = draft
    _fake_search(monkeypatch, lambda q, s: [("Quarterly reviews.", 10, 10)])
    monkeypatch.setattr(rag, "SINGLE_SOURCE_BUDGET", 3000)
    source = {"key": "upload:policy", "kind": "upload", "name": "Access policy.pdf", "text": LONG}
    out = rag.augment_source(source, {"workspace": str(workspace.id)}, user, "Reviews")
    assert out["text"] == "[page 10] Quarterly reviews."


# --- merging and parsing -------------------------------------------------------


def test_merging_is_round_robin_within_budgets():
    a, b = object(), object()
    results = [
        [rag.Passage(a, "a1" * 50), rag.Passage(a, "a2" * 50), rag.Passage(a, "a3" * 50)],
        [rag.Passage(b, "b1" * 50), rag.Passage(a, "a1" * 50)],
    ]
    chosen = rag.select_passages(results, budget=300, per_source=200)
    assert [p.text[:2] for p in chosen] == ["a1", "b1", "a2"]


def test_grounding_chunks_map_back_to_their_source(monkeypatch):
    scope_a = rag.Indexed("library_file_id", "A", ["docs/a1"], "A.pdf")
    scope_b = rag.Indexed("evidence_revision_id", "B", ["docs/b1"], "B", title="B - b.pdf")

    def chunk(name, text, first=0, last=0, title=""):
        return SimpleNamespace(
            retrieved_context=SimpleNamespace(
                document_name=name, title=title, text=text,
                rag_chunk=SimpleNamespace(
                    text=text, page_span=SimpleNamespace(first_page=first, last_page=last)
                ),
            )
        )

    response = SimpleNamespace(candidates=[SimpleNamespace(grounding_metadata=SimpleNamespace(
        grounding_chunks=[chunk("", "from B", 2, 2, title="B - b.pdf"),
                          chunk("docs/a1", "from A"),
                          chunk("", "unknown", title="other.pdf")]
    ))])
    seen = {}

    class Models:
        def generate_content(self, model, contents, config):
            seen["filter"] = config.tools[0].file_search.metadata_filter
            return response

    monkeypatch.setattr(rag, "_client", lambda: SimpleNamespace(models=Models()))
    monkeypatch.setattr(rag, "_store_name", lambda: "fileSearchStores/s")
    passages = rag.file_search("q", [scope_a, scope_b])
    assert [(p.source.value, p.text, p.first_page) for p in passages] == [
        ("B", "from B", 2), ("A", "from A", 0)
    ]
    assert seen["filter"] == 'library_file_id="A" OR evidence_revision_id="B"'


def test_a_short_indexed_upload_is_searched_too(draft, monkeypatch):
    user, workspace, library_file = draft
    sessions_lib.replace_workspace_library(
        workspace, user,
        [{"key": "upload:policy", "kind": "upload", "name": "Access policy.pdf",
          "text": "One short page.", "file": str(library_file.id)}],
    )
    calls = _fake_search(monkeypatch, lambda q, s: [("One short page.", 1, 1)])
    context = {
        "workspace": str(workspace.id),
        "library": ["Upload: Access policy.pdf — One short page."],
        "library_keys": ["upload:policy"],
    }
    out = rag.augment_context(context, user, ["page"])
    assert len(calls) == 1 and rag.PASSAGES_MARK in out["library"][0]


def test_an_upload_known_only_by_its_text_is_indexed_and_stays_linked(
    draft, monkeypatch, settings, tmp_path
):
    user, workspace, _ = draft
    settings.MEDIA_ROOT = tmp_path
    monkeypatch.setattr("core.gemini_file_search.GEMINI_ENABLED", True)
    queued = []
    monkeypatch.setattr("doc_management.tasks.upload_library_file", queued.append)
    old = [{"key": "upload:old", "kind": "upload", "name": "Old policy.pdf",
            "text": "Text extracted before files were indexed."}]
    sessions_lib.replace_workspace_library(workspace, user, old)
    rag.ensure_indexed(workspace, user)

    row = workspace.sources.get(key="upload:old")
    assert row.file is not None and row.file.file_name == "Old policy.txt"
    assert queued == [str(row.file_id)]
    # A later save from a page that does not know the id keeps the link.
    sessions_lib.replace_workspace_library(workspace, user, old)
    assert workspace.sources.get(key="upload:old").file_id == row.file_id


def test_source_names_stop_before_the_passages(draft, monkeypatch):
    user, workspace, _ = draft
    _fake_search(monkeypatch, lambda q, s: [("Reviews are quarterly.", 3, 3)])
    out = rag.augment_context(_context(workspace), user, ["reviews"])
    assert assist.library_names(out)[0] == "Access policy.pdf"
    assert assist.real_sources(["Access policy.pdf"], out) == ["Access policy.pdf"]
