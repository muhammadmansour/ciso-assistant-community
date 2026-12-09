"""The AI request behind "What this document should cover".

For each requirement the evidence document supports, the model gets four
sources and returns a short checklist of what the document must show:

1. the requirement's description,
2. its typical evidence,
3. its questions (the audit questionnaire attached to the requirement),
4. the document template linked to it (``DocumentTemplate.requirements``):
   the headings of its Markdown content.

The items come back as ``{ref_id, text, source}``, the shape of the drafting
page's checklist (``ChecklistItem``: ``text`` + ``refId``).
"""

import json
import re

from automation.workflows.ai_provider import get_llm_strict

MAX_REQUIREMENTS = 10
MAX_ITEMS_PER_REQUIREMENT = 6
MAX_FIELD_CHARS = 3000
MAX_QUESTIONS = 20
MAX_TEMPLATE_ENTRIES = 30

SOURCES = ("description", "typical_evidence", "question", "template")

LANGUAGE_NAMES = {"en": "English", "ar": "Arabic", "fr": "French"}

SYSTEM_PROMPT = """\
You prepare the checklist "What this document should cover" for an evidence \
document in a governance, risk and compliance platform. An auditor will read \
the finished document to decide whether the organization meets each \
requirement below. Your checklist tells the author what the document must \
contain so that it passes.

For each requirement you get up to four sources:
- DESCRIPTION: what the requirement demands. This is the authority.
- TYPICAL EVIDENCE: what auditors usually accept as proof.
- QUESTIONS: what the auditor will ask. Every question must be answerable \
from the document.
- TEMPLATE: the sections the organization's document template for this \
requirement expects. Use them to name and order items; do not add a section \
the requirement does not need.

Build the checklist in this order:
1. List every obligation in DESCRIPTION (each "shall", condition or \
qualification, such as who, nationality, experience, frequency). Each one must \
end up in an item.
2. Add what each QUESTION needs answered and what TYPICAL EVIDENCE proves.
3. Only then use TEMPLATE to group and order those items. Never copy a \
template section's wording as an item; an item states the proof the reader \
will find, in your own words.

Write the checklist this way:
- One item is one thing a reader can find in the document and tick off: a \
statement, a record, a role, a date, a frequency, a signature. Write it as \
what the document shows, for example "Risk levels, and who accepts each", \
not as an instruction ("Define risk levels").
- Cover every obligation in DESCRIPTION and every QUESTION. Merge items that \
ask for the same proof, even across requirements, and keep the item under \
the requirement it serves best.
- Prefer concrete proof over intentions: "The procedure is in use: who runs \
it, how often" beats "A commitment to assess risks".
- At most {max_items} items per requirement, ordered as they would appear in \
the document. Each item at most 15 words.
- Set "source" to where the item mainly comes from: description, \
typical_evidence, question or template.
- Use only the sources. Do not invent standards, laws, numbers or names that \
are not in them. If the sources are empty for a requirement, return one item: \
the requirement's own obligation in plain words.
- Write every item in both languages, whatever the language of the sources: \
"text_en" in English and "text_ar" in Modern Standard Arabic, with the same \
meaning. Keep requirement codes (ref_id) exactly as given.
"""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ref_id": {"type": "string"},
                    "text_en": {"type": "string"},
                    "text_ar": {"type": "string"},
                    "source": {"type": "string", "enum": list(SOURCES)},
                },
                "required": ["ref_id", "text_en", "text_ar", "source"],
            },
        }
    },
    "required": ["items"],
}


class CoveragePromptError(Exception):
    """Bad input or an unreadable model answer; the message is safe to show."""


def _clip(value) -> str:
    return str(value or "").strip()[:MAX_FIELD_CHARS]


def _questions(raw) -> list[str]:
    """Requirement questions are stored as a dict keyed by URN (or, in older
    libraries, a list): each has a text and sometimes choices."""
    entries = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else []
    out = []
    for q in entries:
        if isinstance(q, str):
            text, choices = q, []
        elif isinstance(q, dict):
            text = q.get("text") or q.get("question") or ""
            choices = [
                c.get("value") if isinstance(c, dict) else c
                for c in q.get("choices") or []
            ]
        else:
            continue
        text = _clip(text)
        if not text:
            continue
        choices = [str(c) for c in choices if c]
        out.append(f"{text} (answers: {' / '.join(choices)})" if choices else text)
        if len(out) >= MAX_QUESTIONS:
            break
    return out


def template_outline(content: str) -> list[dict]:
    """The headings of a document template's Markdown, each with the first line
    of text under it: ``[{"title": ..., "description": ...}]``."""
    out: list[dict] = []
    for line in (content or "").splitlines():
        stripped = line.strip()
        heading = re.match(r"^#{1,4}\s+(.+?)\s*#*$", stripped)
        if heading:
            out.append({"title": heading.group(1), "description": ""})
        elif out and stripped and not out[-1]["description"]:
            out[-1]["description"] = stripped.lstrip("-*> ").strip()
    return out


def _template(raw) -> list[str]:
    """A list of strings or objects (``{"title": ..., "description": ...}``),
    as ``template_outline`` returns."""
    out = []
    for entry in raw if isinstance(raw, list) else []:
        if isinstance(entry, dict):
            title = entry.get("title") or entry.get("name") or entry.get("heading") or ""
            detail = entry.get("description") or entry.get("content") or ""
            text = f"{title}: {detail}" if title and detail else title or detail
        else:
            text = entry
        text = _clip(text)
        if text:
            out.append(text)
        if len(out) >= MAX_TEMPLATE_ENTRIES:
            break
    return out


def requirement_sources(requirement) -> dict:
    """The four sources of one ``RequirementNode``. Its document template is
    the English one when several locales are linked."""
    templates = list(requirement.document_templates.all())
    template = next((t for t in templates if t.locale == "en"), None) or (
        templates[0] if templates else None
    )
    return {
        "ref_id": requirement.ref_id or "",
        "name": getattr(requirement, "get_name_translated", None) or requirement.name or "",
        "description": getattr(requirement, "get_description_translated", None)
        or requirement.description
        or "",
        "typical_evidence": requirement.typical_evidence or "",
        "questions": requirement.questions,
        "template": template_outline(template.content) if template else [],
        "template_name": template.name if template else "",
    }


def build_context(requirements: list[dict]) -> str:
    """The user part of the request: one block per requirement."""
    blocks = []
    for r in requirements[:MAX_REQUIREMENTS]:
        lines = [f"## REQUIREMENT {_clip(r.get('ref_id')) or '-'}: {_clip(r.get('name'))}"]
        lines.append(f"DESCRIPTION:\n{_clip(r.get('description')) or '(none)'}")
        lines.append(f"TYPICAL EVIDENCE:\n{_clip(r.get('typical_evidence')) or '(none)'}")
        questions = _questions(r.get("questions"))
        lines.append(
            "QUESTIONS:\n" + ("\n".join(f"- {q}" for q in questions) if questions else "(none)")
        )
        sections = _template(r.get("template"))
        name = _clip(r.get("template_name"))
        lines.append(
            f"TEMPLATE{f' ({name})' if name else ''}:\n"
            + ("\n".join(f"- {s}" for s in sections) if sections else "(none)")
        )
        blocks.append("\n\n".join(lines))
    return "\n\n".join(blocks)


def build_request(requirements: list[dict], locale: str = "en") -> dict:
    """Everything the model call needs, so it can be logged or tested."""
    if not requirements:
        raise CoveragePromptError("No requirement to build a checklist for.")
    return {
        # Both languages come back in one answer; ``locale`` is kept for callers.
        "system_prompt": SYSTEM_PROMPT.format(max_items=MAX_ITEMS_PER_REQUIREMENT),
        "prompt": "Write the checklist for these requirements.",
        "context": build_context(requirements),
        "schema": RESPONSE_SCHEMA,
    }


def parse_items(raw: str, requirements: list[dict]) -> list[dict]:
    """Keep well-formed items for the requirements asked about, at most
    MAX_ITEMS_PER_REQUIREMENT each, as ``{refId, text: {en, ar}, source}``."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise CoveragePromptError("The AI answer could not be read. Try again.")
    known = {str(r.get("ref_id") or "") for r in requirements}
    per_ref: dict[str, int] = {}
    out = []
    for item in data.get("items") or [] if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        ref = str(item.get("ref_id") or "")
        en = str(item.get("text_en") or item.get("text") or "").strip()
        ar = str(item.get("text_ar") or "").strip()
        # One language missing: show the other rather than nothing.
        en, ar = en or ar, ar or en
        if not en or ref not in known:
            continue
        if per_ref.get(ref, 0) >= MAX_ITEMS_PER_REQUIREMENT:
            continue
        per_ref[ref] = per_ref.get(ref, 0) + 1
        source = item.get("source") if item.get("source") in SOURCES else "description"
        out.append({"refId": ref, "text": {"en": en[:200], "ar": ar[:200]}, "source": source})
    return out


def generate_checklist(requirements: list[dict], locale: str = "en") -> list[dict]:
    """Ask the model for the checklist. ``requirements`` are dicts as returned
    by ``requirement_sources``."""
    request = build_request(requirements, locale)
    raw = get_llm_strict().generate(
        request["prompt"],
        context=request["context"],
        schema=request["schema"],
        system_prompt=request["system_prompt"],
    )
    return parse_items(raw, requirements)


STORED_LOCALES = ("en", "ar")


def stored_or_generated(
    requirements, locale: str = "en", generate=None, stored_only: bool = False
) -> dict:
    """The checklist of each ``RequirementNode`` in ``requirements``, in order,
    in ``locale`` (English when that language is not stored).

    Items are written once, in English and Arabic, and stored per requirement
    (RequirementCoverageChecklist): the model is asked only for requirements
    missing either language. With ``stored_only`` the model is never asked:
    those requirements are listed in "missing" instead.
    Returns ``{"items": [...], "generated": [ref_ids], "missing": [ref_ids]}``."""
    from django.db import transaction

    from .models import RequirementCoverageChecklist

    generate = generate or generate_checklist
    stored = {
        c.requirement_id: c
        for c in RequirementCoverageChecklist.objects.filter(
            requirement__in=[r.id for r in requirements]
        )
    }

    def complete(node) -> bool:
        c = stored.get(node.id)
        return c is not None and all(c.items_for(lang) for lang in STORED_LOCALES)

    missing = [r for r in requirements if not complete(r)]
    generated = []
    if missing and not stored_only:
        items = generate([requirement_sources(r) for r in missing], locale=locale)
        by_ref: dict[str, dict[str, list]] = {}
        for item in items:
            langs = by_ref.setdefault(item["refId"], {lang: [] for lang in STORED_LOCALES})
            for lang in STORED_LOCALES:
                langs[lang].append({"text": item["text"][lang], "source": item["source"]})
        with transaction.atomic():
            for node in missing:
                new = by_ref.get(node.ref_id or "")
                if not new:
                    continue  # Nothing usable: ask again next time.
                checklist, _ = RequirementCoverageChecklist.objects.select_for_update().get_or_create(
                    requirement=node
                )
                checklist.items = {**(checklist.items or {}), **new}
                checklist.save()
                stored[node.id] = checklist
                generated.append(node.ref_id or "")

    shown = locale if locale in STORED_LOCALES else "en"
    out = []
    for node in requirements:
        checklist = stored.get(node.id)
        for item in checklist.items_for(shown) if checklist else []:
            out.append(
                {
                    "refId": node.ref_id or "",
                    "text": item.get("text", ""),
                    "source": item.get("source", "description"),
                }
            )
    return {
        "items": out,
        "generated": generated,
        "missing": [r.ref_id or "" for r in requirements if not complete(r)],
    }
