"""Drafting-assistant sessions and the document's library (DocumentSource).

A session starts before its document exists: it then belongs to a folder and
is private to its author. When the document is saved the session is attached
to it, and whoever can see the document can read it. Only the author writes.

The library belongs to the document, not to a session: every session of the
document sees the same items.
"""

import re
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from .models import AssistantMessage, AssistantSession, DocumentSource, DraftWorkspace

MAX_MESSAGES_PER_CALL = 20
MAX_CONTENT_CHARS = 60000
MAX_STEPS = 20
MAX_SOURCES = 60
MAX_SOURCE_TEXT = 300000


class SessionInputError(ValueError):
    """The request is malformed; the message is safe to show."""


def _uuid(raw):
    try:
        return UUID(str(raw))
    except (TypeError, ValueError):
        return None


def message_payload(msg: AssistantMessage) -> dict:
    out = {
        "id": str(msg.id),
        "role": msg.role,
        "kind": msg.kind,
        "content": msg.content,
        "created_at": msg.created_at.isoformat(),
    }
    if msg.steps:
        out["steps"] = msg.steps
    if msg.sources:
        out["sources"] = msg.sources
    if msg.kind == AssistantMessage.Kind.EDIT:
        out["edit"] = {"previous": msg.previous_draft, "undone": msg.undone}
    return out


def session_payload(session: AssistantSession, with_messages=True) -> dict:
    out = {
        "id": str(session.id),
        "container": str(session.container_id) if session.container_id else None,
        "folder": str(session.folder_id),
        "title": session.title,
        "locale": session.locale,
        "status": session.status,
        "outline": session.outline,
        "scope": session.scope,
        "summary": session.summary,
        "created_by": str(session.created_by_id) if session.created_by_id else None,
        "created_at": session.created_at.isoformat(),
        "updated_at": session.updated_at.isoformat(),
    }
    if with_messages:
        out["messages"] = [message_payload(m) for m in session.messages.all()]
    return out


MAX_SCOPE_ITEMS = 100


def clean_scope(raw):
    """None (the whole library) or the chosen library keys."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise SessionInputError("scope must be a list of library keys, or null.")
    keys = []
    for value in raw[:MAX_SCOPE_ITEMS]:
        key = str(value or "").strip()[:300]
        if key and key not in keys:
            keys.append(key)
    return keys


def carried_summary(user, session_id, workspace) -> str:
    """A summary of one of the user's earlier sessions on the same draft."""
    from .assist import summarize_conversation

    uid = _uuid(session_id)
    if not uid or workspace is None:
        return ""
    earlier = AssistantSession.objects.filter(
        id=uid, created_by=user, workspace=workspace
    ).first()
    if earlier is None:
        return ""
    turns = [
        {"role": m.role, "content": m.content}
        for m in earlier.messages.all()
        if m.content and not m.undone
    ]
    return summarize_conversation(earlier.title, turns, earlier.summary)


def _steps(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for step in raw[:MAX_STEPS]:
        if not isinstance(step, dict) or not str(step.get("text") or "").strip():
            continue
        state = step.get("state")
        out.append(
            {
                "text": str(step["text"]).strip()[:500],
                "state": state if state in ("running", "done", "failed") else "done",
            }
        )
    return out


def add_messages(session: AssistantSession, raw_messages) -> list[AssistantMessage]:
    """Append messages in order. Each is {role, content, kind?, steps?, edit?}."""
    if not isinstance(raw_messages, list) or not raw_messages:
        raise SessionInputError("messages must be a non-empty list.")
    if len(raw_messages) > MAX_MESSAGES_PER_CALL:
        raise SessionInputError(
            f"At most {MAX_MESSAGES_PER_CALL} messages can be added at once."
        )
    rows = []
    for raw in raw_messages:
        if not isinstance(raw, dict):
            raise SessionInputError("Each message must be an object.")
        role = raw.get("role")
        if role not in AssistantMessage.Role.values:
            raise SessionInputError("role must be user or assistant.")
        edit = raw.get("edit") if isinstance(raw.get("edit"), dict) else None
        steps = _steps(raw.get("steps"))
        if raw.get("error"):
            kind = AssistantMessage.Kind.ERROR
        elif edit is not None:
            kind = AssistantMessage.Kind.EDIT
        elif steps:
            kind = AssistantMessage.Kind.TASK
        else:
            kind = AssistantMessage.Kind.CHAT
        content = str(raw.get("content") or "")[:MAX_CONTENT_CHARS]
        if not content.strip() and not steps:
            raise SessionInputError("A message needs content or steps.")
        rows.append(
            AssistantMessage(
                session=session,
                role=role,
                kind=kind,
                content=content,
                steps=steps,
                previous_draft=str((edit or {}).get("previous") or "")[:MAX_CONTENT_CHARS],
                undone=bool((edit or {}).get("undone")),
                sources=[
                    str(s)[:300]
                    for s in (raw.get("sources") if isinstance(raw.get("sources"), list) else [])
                    if s
                ][:20],
            )
        )
    with transaction.atomic():
        # One by one, so created_at keeps their order.
        for row in rows:
            row.save()
        AssistantSession.objects.filter(id=session.id).update(updated_at=timezone.now())
    return rows


def attach_sessions(container, user, raw_ids) -> int:
    """Attach the user's own unattached sessions of the container's folder to
    the saved document. The newest active one stays active; others are
    archived (one active session per author and document)."""
    ids = [u for u in (_uuid(r) for r in (raw_ids or [])[:20]) if u]
    if not ids or not getattr(user, "is_authenticated", False):
        return 0
    sessions = list(
        AssistantSession.objects.filter(
            id__in=ids,
            container__isnull=True,
            created_by=user,
            folder_id=container.folder_id,
        ).order_by("-updated_at")
    )
    if not sessions:
        return 0
    has_active = AssistantSession.objects.filter(
        container=container, created_by=user, status=AssistantSession.Status.ACTIVE
    ).exists()
    with transaction.atomic():
        for session in sessions:
            session.container = container
            if session.status == AssistantSession.Status.ACTIVE:
                if has_active:
                    session.status = AssistantSession.Status.ARCHIVED
                has_active = True
            session.save(update_fields=["container", "status", "updated_at"])
    return len(sessions)


# Arabic glyph forms (presentation forms) are only left in PDF text indexed
# before it was turned back into readable Arabic; readable text never has them.
_GLYPH_FORMS = re.compile("[\ufb50-\ufdff\ufe70-\ufeff]")


def readable_text(text: str) -> str:
    """Upload text as readable Arabic, repairing text indexed before the fix."""
    if not text or not _GLYPH_FORMS.search(text):
        return text
    from .assist import fix_rtl_pdf_text

    return fix_rtl_pdf_text(text)


def source_payload(source: DocumentSource) -> dict:
    return {
        "id": str(source.id),
        "key": source.key,
        "kind": source.kind,
        "name": source.name,
        "object_id": str(source.object_id) if source.object_id else None,
        "text": readable_text(source.text),
        "pages": source.pages,
        "status": source.status,
        "always_on": source.always_on,
        "file": str(source.file_id) if source.file_id else None,
        "file_status": source.file.upload_status if source.file_id else None,
    }


def _allowed_files(raw_sources, user, **owner) -> set:
    """The File Search library files these rows may point at: the user's own
    uploads, and those the library already pointed at."""
    from .models import LibraryFile

    wanted = {_uuid(r.get("file")) for r in raw_sources if isinstance(r, dict)} - {None}
    if not wanted:
        return set()
    allowed = set(
        LibraryFile.objects.filter(id__in=wanted, uploaded_by_id=getattr(user, "id", None))
        .values_list("id", flat=True)
    )
    allowed |= set(
        DocumentSource.objects.filter(file_id__in=wanted, **owner).values_list(
            "file_id", flat=True
        )
    )
    return allowed


def _file_for_text(raw, user, kind):
    """An upload sent without its file id: the index made from its text, if
    the user has one (so the link outlives a save from an older page)."""
    from .library_files import text_hash
    from .models import LibraryFile

    text = str(raw.get("text") or "")
    if kind != "upload" or not text or not getattr(user, "is_authenticated", False):
        return None
    return (
        LibraryFile.objects.filter(
            uploaded_by=user,
            file_hash=text_hash(readable_text(text)[:MAX_SOURCE_TEXT]),
        )
        .order_by("-created_at")
        .values_list("id", flat=True)
        .first()
    )


def _source_rows(raw_sources, user, **owner) -> list[DocumentSource]:
    if not isinstance(raw_sources, list):
        raise SessionInputError("sources must be a list.")
    owner_filter = {k: v for k, v in owner.items() if v is not None}
    allowed_files = _allowed_files(raw_sources[:MAX_SOURCES], user, **owner_filter)
    rows, seen = [], set()
    for order, raw in enumerate(raw_sources[:MAX_SOURCES], start=1):
        if not isinstance(raw, dict):
            continue
        kind = raw.get("kind")
        name = str(raw.get("name") or "").strip()[:300]
        if kind not in DocumentSource.Kind.values or not name:
            continue
        object_id = _uuid(raw.get("object_id"))
        if object_id:
            if (kind, object_id) in seen:
                continue
            seen.add((kind, object_id))
        status = raw.get("status")
        pages = str(raw.get("pages") or "0")
        rows.append(
            DocumentSource(
                **owner,
                key=str(raw.get("key") or "")[:300],
                kind=kind,
                name=name,
                object_id=object_id,
                text=readable_text(str(raw.get("text") or ""))[:MAX_SOURCE_TEXT],
                pages=min(int(pages), 100000) if pages.isdigit() else 0,
                status=status
                if status in DocumentSource.Status.values
                else DocumentSource.Status.READY,
                always_on=bool(raw.get("always_on")),
                file_id=_uuid(raw.get("file"))
                if _uuid(raw.get("file")) in allowed_files
                else _file_for_text(raw, user, kind),
                order=order,
                added_by=user if getattr(user, "is_authenticated", False) else None,
            )
        )
    return rows


def replace_sources(container, user, raw_sources) -> list[DocumentSource]:
    """Make the document's library exactly these items, in this order."""
    if raw_sources is None:
        return list(container.sources.all())
    rows = _source_rows(raw_sources, user, container=container)
    with transaction.atomic():
        container.sources.all().delete()
        DocumentSource.objects.bulk_create(rows)
    return list(container.sources.all())


# --- Draft workspace: the library and sessions before the document exists ---


def own_workspace(workspace_id, user):
    """The user's own workspace with this id, or None."""
    uid = _uuid(workspace_id)
    if not uid or not getattr(user, "is_authenticated", False):
        return None
    return DraftWorkspace.objects.filter(id=uid, created_by=user).first()


def workspace_for_write(workspace_id, folder, user):
    """The user's workspace, created on first use with the page's id.
    Raises SessionInputError when the id is taken by someone else's."""
    uid = _uuid(workspace_id)
    if not uid:
        raise SessionInputError("A draft id is required.")
    workspace = DraftWorkspace.objects.filter(id=uid).first()
    if workspace is None:
        return DraftWorkspace.objects.create(id=uid, folder=folder, created_by=user)
    if workspace.created_by_id != user.id:
        raise SessionInputError("This draft belongs to someone else.")
    return workspace


def replace_workspace_library(workspace, user, raw_sources) -> list[DocumentSource]:
    """Make the draft's library exactly these items (every add and removal is
    saved this way). Once saved, it replaces the page's starting library."""
    rows = _source_rows(
        raw_sources, user, workspace=workspace, container=workspace.container
    )
    with transaction.atomic():
        workspace.sources.all().delete()
        DocumentSource.objects.bulk_create(rows)
        if not workspace.library_saved:
            workspace.library_saved = True
            workspace.save(update_fields=["library_saved", "updated_at"])
    return list(workspace.sources.select_related("file"))


def library_payload(workspace) -> dict:
    if workspace is None:
        return {"library_saved": False, "sources": []}
    return {
        "library_saved": workspace.library_saved,
        "sources": [source_payload(s) for s in workspace.sources.select_related("file")],
    }


def attach_workspace(container, user, workspace_id):
    """Attach the user's draft (its library and sessions) to the saved
    document. Returns the workspace, or None."""
    workspace = own_workspace(workspace_id, user)
    if (
        workspace is None
        or workspace.folder_id != container.folder_id
        or (workspace.container_id and workspace.container_id != container.id)
    ):
        return None
    earlier = DraftWorkspace.objects.filter(container=container).exclude(id=workspace.id)
    if earlier.exclude(created_by=user).exists():
        # Someone else's draft owns the document: leave it attached to theirs.
        return None
    with transaction.atomic():
        # A newer draft of the same document (saved as a new version of it)
        # takes over from the author's earlier one.
        earlier.update(container=None)
        workspace.container = container
        workspace.save(update_fields=["container", "updated_at"])
        container.sources.exclude(workspace=workspace).delete()
        workspace.sources.update(container=container)
        attach_sessions(
            container,
            user,
            list(
                workspace.assistant_sessions.filter(container__isnull=True).values_list(
                    "id", flat=True
                )
            ),
        )
    return workspace


RETENTION_DAYS = 90


def purge_old_sessions(days: int = RETENTION_DAYS) -> int:
    """Delete sessions untouched for `days`: archived ones, and ones never
    attached to a document. A document's active session is kept."""
    from datetime import timedelta

    from django.db.models import Q

    cutoff = timezone.now() - timedelta(days=days)
    deleted, _ = (
        AssistantSession.objects.filter(updated_at__lt=cutoff)
        .filter(Q(status=AssistantSession.Status.ARCHIVED) | Q(container__isnull=True))
        .delete()
    )
    # Drafts never saved as a document, untouched for as long.
    deleted += DraftWorkspace.objects.filter(
        container__isnull=True, updated_at__lt=cutoff
    ).delete()[0]
    return deleted


MAX_OUTLINE_SECTIONS = 30
OUTLINE_ORIGINS = ("template", "requirement", "default", "author")


def clean_outline(raw) -> list[dict]:
    """The outline as the session keeps it; malformed sections are dropped."""
    if not isinstance(raw, list):
        raise SessionInputError("outline must be a list.")

    def strings(values, limit):
        if not isinstance(values, list):
            return []
        return [str(v).strip()[:limit] for v in values[:20] if str(v or "").strip()]

    out = []
    for section in raw[:MAX_OUTLINE_SECTIONS]:
        if not isinstance(section, dict):
            continue
        title = str(section.get("title") or "").strip()[:300]
        if not title:
            continue
        origin = section.get("origin")
        out.append(
            {
                "title": title,
                "purpose": str(section.get("purpose") or "").strip()[:1000],
                "origin": origin if origin in OUTLINE_ORIGINS else "requirement",
                "ref_ids": strings(section.get("ref_ids"), 100),
                "sources": strings(section.get("sources"), 300),
            }
        )
    return out


MAX_STATE_CHARS = 500_000


def save_workspace_state(workspace, raw_state) -> dict:
    """Keep the drafting page's state (drafts, brief, settings, step)."""
    import json

    if not isinstance(raw_state, dict):
        raise SessionInputError("state must be an object.")
    if len(json.dumps(raw_state, ensure_ascii=False)) > MAX_STATE_CHARS:
        raise SessionInputError("The draft is too large to keep.")
    workspace.state = raw_state
    workspace.save(update_fields=["state", "updated_at"])
    return workspace.state


def state_payload(workspace, user) -> dict:
    """The page's saved state and its author's active session (messages and
    outline), for reopening the draft."""
    if workspace is None:
        return {"state": {}, "session": None}
    session = (
        workspace.assistant_sessions.filter(
            created_by=user, status=AssistantSession.Status.ACTIVE
        )
        .prefetch_related("messages")
        .order_by("-updated_at")
        .first()
    )
    return {
        "state": workspace.state or {},
        "session": session_payload(session) if session else None,
    }
