"""Retrieval for the drafting assistant, through Gemini File Search.

Library files are indexed in the same File Search store as evidence files:

- an upload, as a ``LibraryFile`` (``library_file_id`` metadata);
- an evidence picked from Muhkam, through its existing ``FileSearchTable``
  (``evidence_revision_id`` metadata).

For each AI request, a short File Search call per query (a chat question, a
section to write, a selection to rework) returns the passages relevant to it.
They replace those sources' text in the context, and the drafting prompts are
unchanged: they keep their JSON answers and citation checks, which a File
Search tool call inside them would not allow.

Every library file is indexed, whatever its size. Files not indexed yet, and
records without a file, keep the text the page sent; any failure falls back to
that text.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import structlog

logger = structlog.get_logger(__name__)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def enabled() -> bool:
    return os.getenv("DRAFT_RAG_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


SEARCH_MODEL = os.getenv("DRAFT_RAG_MODEL", "gemini-2.5-flash")
TOP_K = _env_int("DRAFT_RAG_TOP_K", 12)
# Characters of passages for a whole-library request, and per source in it.
LIBRARY_BUDGET = _env_int("DRAFT_RAG_LIBRARY_BUDGET", 30000)
PER_SOURCE_BUDGET = 7500
# Characters of passages for a single-source request (insert, "Add source").
SINGLE_SOURCE_BUDGET = _env_int("DRAFT_RAG_SINGLE_SOURCE_BUDGET", 20000)
MAX_QUERIES = 12
PARALLEL_SEARCHES = 6

PASSAGES_MARK = "Relevant passages"
RECORD_KINDS = ("evidence",)


class Passage:
    __slots__ = ("source", "text", "first_page", "last_page")

    def __init__(self, source, text, first_page=0, last_page=0):
        self.source = source
        self.text = text
        self.first_page = first_page
        self.last_page = last_page

    def label(self) -> str:
        if not self.first_page:
            return ""
        if self.last_page and self.last_page != self.first_page:
            return f"[pages {self.first_page}-{self.last_page}] "
        return f"[page {self.first_page}] "


# --------------------------------------------------------------------------- #
# Which File Search documents back a library row
# --------------------------------------------------------------------------- #


class Indexed:
    """A library row's File Search scope: the metadata filter and the store
    documents it covers."""

    __slots__ = ("metadata_key", "value", "document_ids", "name", "store", "title")

    def __init__(self, metadata_key, value, document_ids, name, store="", title=""):
        self.metadata_key = metadata_key
        self.value = value
        self.document_ids = set(document_ids)
        self.name = name
        # The display name the file was uploaded under: File Search returns it
        # (not the document id) with each passage.
        self.title = title or name
        # The store the file was indexed in (the evidence store,
        # GEMINI_FILE_SEARCH_STORE_NAME, for both evidence and library files).
        self.store = store

    def filter(self) -> str:
        return f'{self.metadata_key}="{self.value}"'


def _can_view(user, obj, codename: str) -> bool:
    from iam.models import Permission, RoleAssignment

    folder = getattr(obj, "folder", None)
    if folder is None or user is None:
        return False
    try:
        return RoleAssignment.is_access_allowed(
            user=user, perm=Permission.objects.get(codename=codename), folder=folder
        )
    except Permission.DoesNotExist:
        return False


def _evidence_revision(source, user):
    from core.models import Evidence

    if source.kind != "evidence" or not source.object_id:
        return None
    evidence = Evidence.objects.filter(id=source.object_id).first()
    if evidence is None or not _can_view(user, evidence, "view_evidence"):
        return None
    revision = evidence.last_revision
    if revision is None or not revision.attachment:
        return None
    return revision


def indexed_for(source, user) -> Indexed | None:
    """The File Search scope of a library row, when its file is indexed."""
    if source.file_id:
        library_file = source.file
        if library_file and library_file.is_indexed():
            return Indexed(
                "library_file_id",
                str(library_file.id),
                library_file.all_document_ids(),
                source.name,
                library_file.gemini_store_id,
                library_file.file_name,
            )
        return None
    revision = _evidence_revision(source, user)
    if revision is None:
        return None
    file_search = getattr(revision, "file_search", None)
    if file_search is None or not file_search.is_indexed():
        return None
    return Indexed(
        "evidence_revision_id",
        str(revision.id),
        file_search.all_document_ids(),
        source.name,
        getattr(file_search, "gemini_store_id", "") or "",
        # As core.tasks_gemini uploads it.
        f"{revision.evidence.name} - {revision.evidence.filename()}",
    )


def ensure_indexed(workspace, user) -> None:
    """After a library save: every file of the library on its way to File
    Search. Uploads are sent when uploaded; an upload known only by its text
    (from before, or read in the browser) is sent as its text; an evidence
    file through the evidence indexing."""
    if not enabled() or workspace is None:
        return
    try:
        from core.tasks_gemini import ensure_evidence_indexed

        from .library_files import register_text

        for source in workspace_sources(workspace):
            if source.kind == "upload" and not source.file_id and source.text:
                library_file = register_text(
                    source.name, source.text, user, workspace.folder
                )
                if library_file is not None:
                    source.file = library_file
                    source.save(update_fields=["file", "updated_at"])
                continue
            if source.kind != "evidence":
                continue
            revision = _evidence_revision(source, user)
            if revision is not None:
                ensure_evidence_indexed(revision)
    except Exception:
        logger.exception("could not start evidence indexing for the library")


def workspace_sources(workspace):
    from django.db.models import Q

    from .models import DocumentSource

    q = Q(workspace=workspace)
    if workspace.container_id:
        q |= Q(container_id=workspace.container_id)
    return list(
        DocumentSource.objects.filter(q).select_related("file").order_by("order")
    )


# --------------------------------------------------------------------------- #
# File Search
# --------------------------------------------------------------------------- #


def _client():
    from core.gemini_file_search import get_genai_raw_client

    return get_genai_raw_client()


def _store_name() -> str:
    from core.gemini_file_search import GEMINI_FILE_SEARCH_STORE_NAME

    return GEMINI_FILE_SEARCH_STORE_NAME


def file_search(query: str, scopes: list[Indexed], top_k: int = TOP_K) -> list[Passage]:
    """The passages File Search retrieves for ``query`` within ``scopes``.

    The model is only the vehicle for the retrieval: what is used are the
    grounding chunks of its answer, matched back to their source by store
    document (or, failing that, by title)."""
    client = _client()
    # Search the stores the files were indexed in; the configured evidence
    # store for any without one recorded.
    stores = sorted({s.store or _store_name() for s in scopes} - {""})
    if client is None or not stores or not scopes or not query.strip():
        return []
    from google.genai import types

    response = client.models.generate_content(
        model=SEARCH_MODEL,
        # Asked to answer from the files, the model searches them; told only
        # to "search", it may not. Its answer is not used, only what it found.
        contents=(
            "Using only the files, list as short bullet points every fact in "
            "them that is relevant to the request below.\n\nRequest: " + query[:2000]
        ),
        config=types.GenerateContentConfig(
            temperature=0,
            tools=[
                types.Tool(
                    file_search=types.FileSearch(
                        file_search_store_names=stores,
                        metadata_filter=" OR ".join(s.filter() for s in scopes),
                        top_k=top_k,
                    )
                )
            ],
        ),
    )
    by_document = {d: s for s in scopes for d in s.document_ids}
    by_title = {s.title: s for s in scopes}
    passages = []
    for candidate in response.candidates or []:
        metadata = getattr(candidate, "grounding_metadata", None)
        for chunk in getattr(metadata, "grounding_chunks", None) or []:
            context = getattr(chunk, "retrieved_context", None)
            if context is None:
                continue
            rag_chunk = getattr(context, "rag_chunk", None)
            text = (getattr(rag_chunk, "text", None) or context.text or "").strip()
            if not text:
                continue
            scope = by_document.get(getattr(context, "document_name", None) or "")
            if scope is None:
                scope = by_title.get(getattr(context, "title", None) or "")
            if scope is None and len(scopes) == 1:
                scope = scopes[0]
            if scope is None:
                continue
            span = getattr(rag_chunk, "page_span", None)
            passages.append(
                Passage(
                    scope,
                    text,
                    getattr(span, "first_page", None) or 0,
                    getattr(span, "last_page", None) or 0,
                )
            )
    return passages


def search_all(queries: list[str], scopes: list[Indexed], top_k: int = TOP_K):
    """One File Search per query, in parallel: a list of passage lists, in
    query order (a failed search gives an empty list)."""
    queries = [q for q in (str(q or "").strip() for q in queries) if q][:MAX_QUERIES]
    if not queries:
        return []

    def one(query):
        try:
            return file_search(query, scopes, top_k)
        except Exception:
            logger.exception("File Search retrieval failed")
            return []

    if len(queries) == 1:
        return [one(queries[0])]
    with ThreadPoolExecutor(max_workers=min(PARALLEL_SEARCHES, len(queries))) as pool:
        return list(pool.map(one, queries))


def select_passages(results: list[list[Passage]], budget: int, per_source: int):
    """Merge the passages of several searches: each search's best first
    (round robin, so every section of a draft gets its own), without
    duplicates, within the budget and per-source cap."""
    chosen, seen, used, per = [], set(), 0, {}
    longest = max((len(r) for r in results), default=0)
    for rank in range(longest):
        for result in results:
            if rank >= len(result):
                continue
            p = result[rank]
            key = (id(p.source), p.text[:200])
            if key in seen:
                continue
            size = len(p.text)
            if used + size > budget or per.get(id(p.source), 0) + size > per_source:
                continue
            seen.add(key)
            chosen.append(p)
            used += size
            per[id(p.source)] = per.get(id(p.source), 0) + size
    return chosen


def _format(passages: list[Passage]) -> str:
    def order(p):
        return (p.first_page or 0, p.last_page or 0)

    return "\n…\n".join(f"{p.label()}{p.text}" for p in sorted(passages, key=order))


def _line_head(line: str) -> str:
    """"Kind: name" of a library line ("Kind: name — text")."""
    return line.split(" — ", 1)[0].strip()


# --------------------------------------------------------------------------- #
# Applying retrieval to a request
# --------------------------------------------------------------------------- #


def augment_context(context, user, queries: list[str]) -> dict:
    """The context with each indexed library file replaced by its passages
    relevant to ``queries``. Unchanged when retrieval is off, the draft is not
    the user's, nothing is indexed, or anything fails."""
    if not enabled() or not isinstance(context, dict):
        return context
    try:
        return _augment(context, user, queries)
    except Exception:
        logger.exception("retrieval failed; using the page's library text")
        return context


def _augment(context: dict, user, queries: list[str]) -> dict:
    from .assistant_sessions import own_workspace

    library = context.get("library")
    keys = context.get("library_keys")
    if not isinstance(library, list) or not isinstance(keys, list):
        return context
    if len(library) != len(keys):
        return context
    workspace = own_workspace(context.get("workspace"), user)
    if workspace is None:
        return context
    by_key = {s.key: s for s in workspace_sources(workspace) if s.key}

    scopes = {}  # library index -> Indexed
    for i, key in enumerate(keys):
        source = by_key.get(str(key or ""))
        if source is None:
            continue
        scope = indexed_for(source, user)
        if scope is not None:
            scopes[i] = scope
    if not scopes:
        return context

    unique = list({(s.metadata_key, s.value): s for s in scopes.values()}.values())
    results = search_all(queries, unique)
    if not any(results):
        return context
    chosen = select_passages(results, LIBRARY_BUDGET, PER_SOURCE_BUDGET)
    by_scope = {}
    for p in chosen:
        by_scope.setdefault((p.source.metadata_key, p.source.value), []).append(p)

    new_library = list(library)
    done = set()
    for i, scope in scopes.items():
        line = str(library[i])
        head = _line_head(line)
        source = by_key.get(str(keys[i]))
        if source is not None and source.kind in RECORD_KINDS and " — " in line:
            # A record: the page's fields stay, its file's passages follow.
            head = f"{head} — {line.split(' — ', 1)[1][:1500].strip()}"
        ident = (scope.metadata_key, scope.value)
        if ident in done:
            new_library[i] = head
            continue
        done.add(ident)
        found = by_scope.get(ident)
        if found:
            new_library[i] = (
                f"{head}\n{PASSAGES_MARK} (excerpts of its file):\n{_format(found)}"
            )
        else:
            new_library[i] = f"{head}\n({PASSAGES_MARK}: none matched this request)"
    return {**context, "library": new_library, "retrieved": True}


def augment_source(source, context, user, query: str):
    """For a single-source request: an indexed upload longer than the
    request's budget, or an evidence's file, contributes its passages relevant
    to ``query`` (the section) instead of its text."""
    if not enabled() or not isinstance(source, dict) or not isinstance(context, dict):
        return source
    try:
        from .assistant_sessions import own_workspace

        workspace = own_workspace(context.get("workspace"), user)
        key = str(source.get("key") or "")
        if workspace is None or not key:
            return source
        row = next((s for s in workspace_sources(workspace) if s.key == key), None)
        if row is None:
            return source
        text = str(source.get("text") or "")
        is_record = row.kind in RECORD_KINDS
        scope = indexed_for(row, user)
        if scope is None:
            return source
        results = search_all([query or row.name], [scope], top_k=max(TOP_K, 20))
        chosen = select_passages(results, SINGLE_SOURCE_BUDGET, SINGLE_SOURCE_BUDGET)
        if not chosen:
            return source
        body = _format(chosen)
        if is_record and text:
            body = f"{text[:2000]}\n\nFrom its file:\n{body}"
        return {**source, "text": body}
    except Exception:
        logger.exception("single-source retrieval failed")
        return source


# --------------------------------------------------------------------------- #
# Queries per request
# --------------------------------------------------------------------------- #


def chat_queries(messages, context) -> list[str]:
    last = ""
    if isinstance(messages, list):
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role") != "assistant":
                last = str(message.get("content") or "")
                break
    return [last[:1000]] if last.strip() else []


def requirement_queries(context) -> list[str]:
    out = []
    if not isinstance(context, dict):
        return out
    head = " ".join(str(context.get(k) or "") for k in ("title", "brief")).strip()
    if head:
        out.append(head[:1000])
    for req in (context.get("requirements") or [])[:8]:
        if isinstance(req, dict):
            out.append(
                " ".join(
                    str(req.get(k) or "") for k in ("ref_id", "name", "description")
                ).strip()[:800]
            )
    return out


def section_queries(sections, context=None) -> list[str]:
    out = []
    for section in sections or []:
        if not isinstance(section, dict):
            continue
        parts = [
            str(section.get(k) or "")
            for k in ("title", "purpose", "detail", "description")
        ]
        text = " ".join(p for p in parts if p).strip()
        if text:
            out.append(text[:800])
    if not out and context is not None:
        return requirement_queries(context)
    return out


def draft_queries(context) -> list[str]:
    """Each heading of the draft with the start of its text."""
    draft = str((context or {}).get("draft") or "") if isinstance(context, dict) else ""
    out, current = [], ""
    for line in draft.splitlines():
        if line.startswith("#"):
            if current.strip():
                out.append(current[:600])
            current = line.lstrip("# ")
        elif len(current) < 600:
            current += " " + line
    if current.strip():
        out.append(current[:600])
    return out or requirement_queries(context)
