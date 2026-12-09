"""Carry last cycle's evidence forward to this cycle's audit.

Three steps, matching the "Draft requirement evidence from last cycle" page:

* ``scopes``: the sections of an audit's framework, to narrow both sides.
* ``plan``: for each requirement of the destination audit, find the source
  requirement (same requirement, or same code in another framework edition),
  list what it had as evidence and propose what to do with it.
* ``run``: carry out the confirmed rows. Nothing is copied before this.

``recheck`` asks the AI to review the proposed actions in the light of
documents the user supplied (for example "what changed in this edition").
"""

import json
import os
import re

from django.core.files.base import ContentFile
from django.db import transaction

from core.models import (
    ComplianceAssessment,
    Evidence,
    EvidenceRevision,
    RequirementAssessment,
    RequirementNode,
)

from .models import DocumentContainer, DocumentRevision, ManagedDocument


class CarryForwardError(Exception):
    """Bad input from the client; the message is safe to show."""


# Match kinds, shown as the "Match" column.
SAME_CODE = "same_code"
NO_SOURCE = "no_source"
NEEDS_LOOK = "needs_look"
NO_MATCH = "no_match"

# Actions, shown as the "What to do" column.
DUPLICATE = "duplicate"
DRAFT_NEW = "draft_new"
LOAD_LIBRARY = "load_library"
SKIP = "skip"
ACTIONS = (DUPLICATE, DRAFT_NEW, LOAD_LIBRARY, SKIP)

# Create as: a draft copy for this cycle, or a link to the same object.
CREATE_DRAFTS = "drafts"
CREATE_LINKS = "links"

TAKE_VALUES = ("both", "documents", "evidences")

# Results that mean last cycle's evidence did not fully meet the requirement.
WEAK_RESULTS = {"non_compliant", "partially_compliant"}

MAX_ROWS = 500
MAX_RUN_ROWS = 200
MAX_HELP_DOCS = 5
MAX_HELP_CHARS = 15000


# --------------------------------------------------------------------------- #
# Scopes
# --------------------------------------------------------------------------- #


def _nodes_by_urn(framework):
    return {n.urn: n for n in RequirementNode.objects.filter(framework=framework)}


def _ancestors(node, nodes):
    seen = set()
    while node and node.parent_urn and node.parent_urn not in seen:
        seen.add(node.parent_urn)
        node = nodes.get(node.parent_urn)
        if node:
            yield node


def scopes(audit: ComplianceAssessment) -> list[dict]:
    """The framework's sections (non-assessable nodes), each with how many of
    the audit's requirements it holds and how many have evidence."""
    nodes = _nodes_by_urn(audit.framework)
    totals: dict[str, int] = {}
    with_evidence: dict[str, int] = {}
    ras = (
        RequirementAssessment.objects.filter(
            compliance_assessment=audit, requirement__assessable=True
        )
        .select_related("requirement")
        .prefetch_related("evidences")
    )
    for ra in ras:
        has = bool(ra.evidences.all())
        for parent in _ancestors(ra.requirement, nodes):
            totals[parent.urn] = totals.get(parent.urn, 0) + 1
            if has:
                with_evidence[parent.urn] = with_evidence.get(parent.urn, 0) + 1

    def depth(node):
        return sum(1 for _ in _ancestors(node, nodes))

    out = [
        {
            "urn": n.urn,
            "ref_id": n.ref_id or "",
            "name": n.get_name_translated or n.name or "",
            "depth": depth(n),
            "total": totals[n.urn],
            "with_evidence": with_evidence.get(n.urn, 0),
        }
        for n in nodes.values()
        if not n.assessable and totals.get(n.urn)
    ]
    out.sort(key=lambda s: (s["ref_id"] or "", s["name"] or ""))
    return out


# --------------------------------------------------------------------------- #
# Plan
# --------------------------------------------------------------------------- #


def _in_scope(ra, scope_urn, nodes):
    if not scope_urn:
        return True
    return any(p.urn == scope_urn for p in _ancestors(ra.requirement, nodes))


def _scoped_ras(audit, scope_urn):
    nodes = _nodes_by_urn(audit.framework)
    if scope_urn and scope_urn not in nodes:
        raise CarryForwardError("The scope is not part of this audit's framework.")
    ras = (
        RequirementAssessment.objects.filter(
            compliance_assessment=audit, requirement__assessable=True
        )
        .select_related("requirement")
        .prefetch_related("evidences", "applied_controls")
        .order_by("requirement__order_id", "requirement__ref_id")
    )
    return [ra for ra in ras if _in_scope(ra, scope_urn, nodes)]


def _norm(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _document_is_approved(container):
    return any(
        d.current_revision
        and d.current_revision.status in DocumentRevision.APPROVED_STATUSES
        for d in container.documents.all()
    )


def _items_for(ra, take, approved_only, can_view):
    """Last cycle's evidence for one requirement: its evidences and the
    documents linked to its applied controls."""
    items = []
    if take in ("both", "evidences"):
        for e in ra.evidences.all():
            if not can_view("evidence", e):
                continue
            items.append(
                {
                    "kind": "evidence",
                    "id": str(e.id),
                    "name": e.name,
                    "status": e.status,
                    "approved": e.status == Evidence.Status.APPROVED,
                }
            )
    if take in ("both", "documents"):
        containers = (
            DocumentContainer.objects.filter(applied_controls__in=ra.applied_controls.all())
            .distinct()
            .prefetch_related("documents__current_revision")
        )
        for c in containers:
            if not can_view("document", c):
                continue
            items.append(
                {
                    "kind": "document",
                    "id": str(c.id),
                    "name": c.name or c.ref_id or str(c.id),
                    "status": "approved" if _document_is_approved(c) else "draft",
                    "approved": _document_is_approved(c),
                }
            )
    if approved_only:
        kept = [i for i in items if i["approved"]]
        return kept, len(items) - len(kept)
    return items, 0


def plan(
    source: ComplianceAssessment,
    destination: ComplianceAssessment,
    source_scope: str = "",
    destination_scope: str = "",
    take: str = "both",
    approved_only: bool = True,
    can_view=lambda kind, obj: True,
    limit_to: set | None = None,
) -> dict:
    """``limit_to``: only these destination requirement assessment ids (for a
    workflow started from one control or one requirement)."""
    if source.id == destination.id:
        raise CarryForwardError("Pick two different audits.")
    if take not in TAKE_VALUES:
        raise CarryForwardError("'take' must be one of: " + ", ".join(TAKE_VALUES))

    same_framework = source.framework_id == destination.framework_id
    source_ras = _scoped_ras(source, source_scope)
    by_urn = {ra.requirement.urn: ra for ra in source_ras}
    by_code = {}
    for ra in source_ras:
        if ra.requirement.ref_id:
            by_code.setdefault(ra.requirement.ref_id.strip().lower(), ra)

    rows = []
    dest_ras = _scoped_ras(destination, destination_scope)
    if limit_to is not None:
        dest_ras = [ra for ra in dest_ras if str(ra.id) in limit_to]
    for dest in dest_ras[:MAX_ROWS]:
        req = dest.requirement
        src = by_urn.get(req.urn) if same_framework else None
        if src is None and req.ref_id:
            src = by_code.get(req.ref_id.strip().lower())

        items, held_back = _items_for(src, take, approved_only, can_view) if src else ([], 0)
        reasons = []
        if src is None:
            match = NO_MATCH
        elif not items:
            match = NO_SOURCE
            if held_back:
                reasons.append("not_approved")
        else:
            match = SAME_CODE
            if src.result in WEAK_RESULTS:
                reasons.append("weak_result")
            if not same_framework and (
                _norm(src.requirement.description) != _norm(req.description)
            ):
                reasons.append("text_changed")
            if reasons:
                match = NEEDS_LOOK

        action = {
            SAME_CODE: DUPLICATE,
            NEEDS_LOOK: LOAD_LIBRARY,
            NO_SOURCE: DRAFT_NEW,
            NO_MATCH: DRAFT_NEW,
        }[match]

        rows.append(
            {
                "destination_ra": str(dest.id),
                "destination_ref": req.ref_id or "",
                "destination_name": req.name or "",
                "destination_has_evidence": bool(dest.evidences.all()),
                "source_ra": str(src.id) if src else None,
                "source_ref": (src.requirement.ref_id or "") if src else "",
                "source_result": src.result if src else None,
                "items": items,
                "held_back": held_back,
                "match": match,
                "reasons": reasons,
                "action": action,
            }
        )

    return {
        "same_framework": same_framework,
        "source": {"id": str(source.id), "name": source.name},
        "destination": {"id": str(destination.id), "name": destination.name},
        "rows": rows,
    }


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


def _copy_evidence(evidence, folder, year_label):
    copy = Evidence.objects.create(
        name=f"{evidence.name} ({year_label})" if year_label else evidence.name,
        description=evidence.description,
        folder=folder,
        status=Evidence.Status.DRAFT,
    )
    last = evidence.revisions.order_by("-version").first()
    if last and (last.attachment or last.link):
        revision = EvidenceRevision(
            evidence=copy,
            version=1,
            link=last.link,
            observation=last.observation,
            folder=folder,
        )
        if last.attachment:
            try:
                with last.attachment.open("rb") as f:
                    revision.attachment = ContentFile(
                        f.read(), name=os.path.basename(last.attachment.name)
                    )
            except (FileNotFoundError, OSError):
                revision.attachment = None
        revision.save()
    return copy


def _copy_document(container, folder, year_label, user):
    copy = DocumentContainer.objects.create(
        document_type=container.document_type,
        name=f"{container.name} ({year_label})" if year_label else container.name,
        description=container.description,
        folder=folder,
    )
    for doc in container.documents.all():
        source_rev = doc.current_revision
        new_doc = ManagedDocument.objects.create(
            container=copy,
            locale=doc.locale,
            default_locale=doc.default_locale,
            name=doc.name,
            description=doc.description,
        )
        revision = DocumentRevision(
            document=new_doc,
            version_number=1,
            status=DocumentRevision.Status.DRAFT,
            author=user,
            change_summary="Carried forward from last cycle",
        )
        if source_rev:
            revision.content = source_rev.content
            revision.source = source_rev.source
            revision.url = source_rev.url
            if source_rev.file:
                try:
                    with source_rev.file.open("rb") as f:
                        revision.file = ContentFile(
                            f.read(), name=os.path.basename(source_rev.file.name)
                        )
                except (FileNotFoundError, OSError):
                    revision.file = None
        revision.save()
        new_doc.current_revision = revision
        new_doc.save()
    return copy


def run(
    destination: ComplianceAssessment,
    rows: list,
    create_as: str,
    year_label: str,
    user,
    can_view_item,
) -> list[dict]:
    """Carry out the "duplicate" rows. Other actions need no change on the
    server: draft and library rows are opened in the drafting page.

    ``can_view_item(kind, obj)`` says whether the user may read a source item,
    so the run cannot copy what the user could not open."""
    if create_as not in (CREATE_DRAFTS, CREATE_LINKS):
        raise CarryForwardError("'create_as' must be 'drafts' or 'links'.")
    if not isinstance(rows, list) or not rows:
        raise CarryForwardError("Nothing to run.")
    if len(rows) > MAX_RUN_ROWS:
        raise CarryForwardError(f"At most {MAX_RUN_ROWS} rows per run.")

    year_label = (year_label or "").strip()[:20]
    results = []
    with transaction.atomic():
        for row in rows:
            if not isinstance(row, dict) or row.get("action") != DUPLICATE:
                continue
            try:
                dest = RequirementAssessment.objects.get(
                    id=row.get("destination_ra"), compliance_assessment=destination
                )
            except (RequirementAssessment.DoesNotExist, ValueError, TypeError):
                raise CarryForwardError("A row is not part of the destination audit.")
            folder = destination.folder
            created = []
            controls = list(dest.applied_controls.all())
            for item in row.get("items") or []:
                kind, item_id = item.get("kind"), item.get("id")
                if kind == "evidence":
                    source = Evidence.objects.filter(id=item_id).first()
                    if not source or not can_view_item("evidence", source):
                        continue
                    target = (
                        _copy_evidence(source, folder, year_label)
                        if create_as == CREATE_DRAFTS
                        else source
                    )
                    dest.evidences.add(target)
                    created.append(
                        {"kind": "evidence", "id": str(target.id), "name": target.name}
                    )
                elif kind == "document":
                    source = (
                        DocumentContainer.objects.filter(id=item_id)
                        .prefetch_related("documents__current_revision")
                        .first()
                    )
                    if not source or not can_view_item("document", source):
                        continue
                    if create_as == CREATE_DRAFTS:
                        target = _copy_document(source, folder, year_label, user)
                        target.applied_controls.add(
                            *source.applied_controls.all(), *controls
                        )
                    else:
                        target = source
                        target.applied_controls.add(*controls)
                    created.append(
                        {"kind": "document", "id": str(target.id), "name": target.name}
                    )
            results.append({"destination_ra": str(dest.id), "created": created})
    return results


# --------------------------------------------------------------------------- #
# AI re-check
# --------------------------------------------------------------------------- #

RECHECK_SYSTEM_PROMPT = (
    "You help a compliance team carry last cycle's evidence forward to this "
    "cycle's audit. You get a table of requirement rows with the proposed action "
    "for each, and documents the team supplied (for example what changed in the "
    "new edition, or an assessor's feedback). For each row where the documents "
    "give a reason to change the action, propose the new action and say why in "
    "one short sentence. Actions: duplicate (copy last cycle's evidence and "
    "update it), draft_new (write new evidence), load_library (start a new draft "
    "with the old evidence as a source), skip. Only use what the documents say; "
    "leave rows the documents do not touch out of the answer. Write the reason "
    "in the language of the documents."
)

RECHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "destination_ra": {"type": "string"},
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "reason": {"type": "string"},
                },
                "required": ["destination_ra", "action", "reason"],
            },
        }
    },
    "required": ["suggestions"],
}


def recheck(rows: list, documents: list) -> list[dict]:
    from automation.workflows.ai_provider import get_llm_strict

    if not isinstance(rows, list) or not rows:
        raise CarryForwardError("Nothing to check.")
    if not isinstance(documents, list) or not documents:
        raise CarryForwardError("Add at least one document that helps the mapping.")

    table = []
    ids = set()
    for row in rows[:MAX_ROWS]:
        if not isinstance(row, dict):
            continue
        ids.add(str(row.get("destination_ra")))
        items = ", ".join(str(i.get("name", ""))[:120] for i in row.get("items") or [])
        table.append(
            f"- id={row.get('destination_ra')} | last cycle {row.get('source_ref') or '-'}"
            f" -> this cycle {row.get('destination_ref')} {str(row.get('destination_name', ''))[:200]}"
            f" | match={row.get('match')} | action={row.get('action')}"
            f" | old evidence: {items or 'none'}"
        )

    budget = MAX_HELP_CHARS
    parts = []
    for doc in documents[:MAX_HELP_DOCS]:
        if not isinstance(doc, dict) or budget <= 0:
            continue
        text = str(doc.get("text") or "")[:budget]
        budget -= len(text)
        parts.append(f"### {str(doc.get('name') or 'Document')[:200]}\n{text}")
    if not parts:
        raise CarryForwardError("The documents have no text to read.")

    context = "## Rows\n" + "\n".join(table) + "\n\n## Documents\n" + "\n\n".join(parts)
    raw = get_llm_strict().generate(
        "Review the proposed actions.",
        context=context,
        schema=RECHECK_SCHEMA,
        system_prompt=RECHECK_SYSTEM_PROMPT,
    )
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise CarryForwardError("The AI answer could not be read. Try again.")
    out = []
    for s in data.get("suggestions") or []:
        if (
            isinstance(s, dict)
            and str(s.get("destination_ra")) in ids
            and s.get("action") in ACTIONS
        ):
            out.append(
                {
                    "destination_ra": str(s["destination_ra"]),
                    "action": s["action"],
                    "reason": str(s.get("reason") or "")[:300],
                }
            )
    return out
