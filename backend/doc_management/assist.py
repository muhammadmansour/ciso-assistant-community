"""AI help while drafting a document: the assistant chat, translation, the
proposed outline ("Plan it") and the first draft ("Write a draft").

All go through the workflow AI client (Gemini). Inputs are clipped here, so a
long draft or a long conversation cannot turn into an unbounded model call.
"""

import json
import re

from automation.workflows.ai_provider import (
    TruncatedCompletion,
    get_llm_strict,
    unattended_max_output_tokens,
    words_to_output_tokens,
)

MAX_MESSAGES = 20
MAX_MESSAGE_CHARS = 4000
MAX_DRAFT_CHARS = 20000
MAX_TRANSLATE_CHARS = 30000
MAX_LIST_ITEMS = 30
MAX_FIELD_CHARS = 2000

# A source can be a blank form: its fields still hold placeholders.
BLANK_FIELDS_RULE = (
    "Text in square brackets in a source (e.g. \"[decision date]\") is an "
    "empty field of a blank form, not a value: treat that value as missing, "
    "never as a fact, and say the source is a blank template."
)

# The document reads as the organization's own: where its content came from
# is shown on the page (the Source line of a suggestion or a drafted
# section), never in the text.
NO_SOURCE_NAMES_RULE = (
    "Never name a source, file, document or library item in the document text, "
    "and never write citations or phrases such as \"(Source: ...)\", "
    "\"according to ...\" or \"as stated in ...\". Write the facts "
    "themselves. Requirement codes may still be cited."
)

LANGUAGE_NAMES = {
    "en": "English",
    "ar": "Arabic",
    "fr": "French",
    "es": "Spanish",
    "de": "German",
}

CHAT_SYSTEM_PROMPT = (
    "You help a governance, risk and compliance team draft an evidence document "
    "inside a compliance platform. The document must show that an organization "
    "meets the requirements listed in the context. Base claims about the "
    "organization only on the context; when something is not there, say what "
    "the user needs to supply instead of inventing it. "
    + BLANK_FIELDS_RULE
    + " In \"draft\": "
    + NO_SOURCE_NAMES_RULE
    + "\n"
    "Never say in \"reply\" that a gap is filled unless the document now states "
    "the missing facts themselves.\n"
    "Requests are of two kinds; tell them apart and act on each:\n"
    "1. STRUCTURE: adding, removing, renaming, splitting, merging or reordering "
    "sections or headings, adding an introduction, a conclusion, a table or a "
    "list, changing the layout or the formatting. Do exactly what the user asks, "
    "at once, without asking them to clarify a request you can carry out. "
    "Structure needs no source. A section you add gets a fitting heading and, "
    "under it, either content a LIBRARY item states (list that item in "
    "\"sources\") or one guidance line starting with \"\u270e\" that says what "
    "the author must supply.\n"
    "2. CONTENT: facts about the organization (who, what, when, decisions, "
    "numbers, procedures). Write them only from the LIBRARY items: look through "
    "them for what the section needs and use what they state. When no LIBRARY "
    "item states it, do not invent it: put a \"\u270e\" guidance line instead and "
    "say in \"reply\" which source to add to the library.\n"
    "3. WRITING: making the text richer, more detailed, clearer, more formal, "
    "shorter or better organized. Never refuse it and never ask for more "
    "sources first. Do it with (a) every relevant detail the LIBRARY items give "
    "that the draft does not use yet (list those items in \"sources\"); (b) "
    "explanation of each section's purpose, method, scope, roles and how it "
    "meets the requirements, in general professional terms that state no new "
    "facts about the organization (no names, dates, numbers or decisions the "
    "LIBRARY does not give); (c) a \"\u270e\" guidance line where a specific "
    "fact is still missing. Then say in \"reply\" what you expanded and which "
    "facts would make it stronger.\n"
    "Set \"kind\" to \"structure\", \"content\" or \"writing\" for the request "
    "you carried out (\"content\" when it adds facts).\n"
    "When there is a current draft and the latest message asks to change it, "
    "apply the change and return the WHOLE updated document in \"draft\", as "
    "Markdown, keeping everything you were not asked to change exactly as it "
    "was; set \"action\" to \"edit\". Then say in \"reply\", in one or two "
    "sentences, what you changed. Never paste the document into \"reply\".\n"
    "When there is NO draft yet but there is an OUTLINE (the sections the draft "
    "will be written from), a structure request changes the outline: return the "
    "WHOLE updated outline in \"outline\" (each section's \"title\" and "
    "\"purpose\", in the outline's language, keeping the sections you were not "
    "asked to change exactly as they were, in order) and set \"action\" to "
    "\"outline\". Leave \"draft\" empty then.\n"
    "With NO draft yet, there is no text to write into: when the message asks "
    "you to write or fill a section (\"write the introduction\"), do not claim "
    "you wrote it. Put what that section should say into its \"purpose\" in "
    "the outline (action \"outline\", the other sections unchanged), and say "
    "in \"reply\" that its text is written when the user clicks Write draft.\n"
    "When the message is a question or asks for advice, answer it briefly in "
    "\"reply\" and leave \"draft\" empty.\n"
    "Set \"action\" to \"edit\" or \"outline\" only when the latest message asks "
    "you to change the document or the outline. For anything else (a question, \"are you sure?\", \"why?\", "
    "a request for an explanation or advice) set \"action\" to \"answer\" and "
    "leave \"draft\" empty: never change the document unasked.\n"
    "Never translate the document or write it in another language: Arabic and "
    "English are separate versions, translated with the \"Translate to other "
    "languages\" button. If asked to translate, say so in \"reply\".\n"
    "SOURCES: every fact about the organization you add to \"draft\", and every "
    "such fact in \"reply\" meant for the document, must be stated by a LIBRARY "
    "item (general explanatory wording for a WRITING request is not a fact). List "
    "the names of the LIBRARY items you used in \"sources\", exactly as the "
    "LIBRARY gives them. The user's messages are NOT a source: when the user "
    "asks to add something no LIBRARY item states (even if they give the facts "
    "themselves), leave \"draft\" empty and say in \"reply\" which source "
    "must be added to the library first (for example the signed decision or "
    "the minutes). Structure (headings, sections, order, layout, guidance "
    "lines) and removing text need no source.\n"
    "Write \"reply\" in the language of the user's message."
)

CHAT_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "draft": {"type": "string"},
        "sources": {"type": "array", "items": {"type": "string"}},
        "outline": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "purpose": {"type": "string"},
                },
                "required": ["title", "purpose"],
            },
        },
        "action": {"type": "string", "enum": ["answer", "edit", "outline"]},
        "kind": {"type": "string", "enum": ["structure", "content", "writing"]},
    },
    "required": ["action", "reply", "draft", "sources"],
}

# Said instead of the model's reply when it changed the draft without a
# library item behind the change.
NO_SOURCE_REPLY = {
    "en": (
        "The draft was not changed: no library item states this. Add a source "
        "that does (for example the signed decision or the minutes) to the "
        "library, then ask again."
    ),
    "ar": (
        "لم تُغيَّر المسودة: لا يوجد عنصر في المكتبة ينص على ذلك. أضف إلى المكتبة "
        "مصدراً ينص عليه (مثل القرار الموقّع أو المحضر) ثم اطلب مرة أخرى."
    ),
}


def library_names(context) -> list[str]:
    """The names of the library items in the context ("Kind: name — text")."""
    items = context.get("library") if isinstance(context, dict) else None
    names = []
    for item in items if isinstance(items, list) else []:
        # "Kind: name — text", or with retrieval "Kind: name" then passages on
        # the next lines: the name ends at either.
        head = str(item or "").split("\n", 1)[0].split(" — ", 1)[0]
        name = head.split(": ", 1)[1] if ": " in head else head
        if name.strip():
            names.append(name.strip())
    return names


def real_sources(claimed, context) -> list[str]:
    """The claimed sources that are library items, by their library name."""
    names = library_names(context)
    out = []
    for raw in claimed if isinstance(claimed, list) else []:
        c = str(raw or "").strip().lower()
        if not c:
            continue
        for name in names:
            n = name.lower()
            if (n == c or n in c or c in n) and name not in out:
                out.append(name)
    return out


USE_TRANSLATE_REPLY = {
    "en": "Arabic and English are separate versions of this document. Use "
    "\"Translate to other languages\" in the AI tab: its changes are highlighted "
    "in the other version to accept, edit or ignore.",
    "ar": "العربية والإنجليزية نسختان منفصلتان من هذا المستند. استخدم «الترجمة إلى "
    "لغات أخرى» في تبويب الذكاء الاصطناعي: تظهر تغييراتها في النسخة الأخرى "
    "لتقبلها أو تعدّلها أو تتجاهلها.",
}


def _letters(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha())


def _is_arabic(text: str) -> bool:
    """Mostly Arabic letters (rather than Latin)."""
    arabic = sum(1 for ch in text if "\u0600" <= ch <= "\u06ff")
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    return arabic > latin


def _same_text(a: str, b: str) -> bool:
    """Equal but for spacing and blank lines."""
    squash = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    return squash(a) == squash(b)


def _added_lines(before: str, after: str) -> list[str]:
    """Lines of `after` that `before` does not have: what an edit adds."""
    seen = {line.strip() for line in before.splitlines() if line.strip()}
    return [line for line in after.splitlines() if line.strip() and line.strip() not in seen]


def _is_structure_line(line: str) -> bool:
    """A heading, a guidance line ("\u270e ..."), a rule or a table border:
    structure, which needs no library source."""
    text = line.strip().lstrip(">").strip()
    if text.startswith("#") or text in {"---", "***", "___"}:
        return True
    if set(text) <= set("|-: "):
        return True
    return text.lstrip("-*_ ").startswith("\u270e")


def _added_content(before: str, after: str) -> list[str]:
    """The added lines that state something (not structure)."""
    return [line for line in _added_lines(before, after) if not _is_structure_line(line)]

TRANSLATE_SYSTEM_PROMPT = (
    "You translate compliance documents. Translate the Markdown you are given "
    "into {language}. Keep the Markdown structure exactly: headings, lists, "
    "tables, emphasis and links. Do not translate requirement reference IDs, "
    "link targets (anything inside parentheses after a link, such as "
    "document:<id>), code, or product names. Return only the translated "
    "Markdown, with no preamble."
)


class AssistInputError(ValueError):
    """The request is malformed; the message is safe to show the user."""


def _clip(value, limit=MAX_FIELD_CHARS) -> str:
    return str(value or "")[:limit]


def _clip_list(values) -> list[str]:
    if not isinstance(values, list):
        return []
    return [_clip(v, 500) for v in values[:MAX_LIST_ITEMS] if v]


MAX_SUMMARY_CHARS = 2500
MAX_LIBRARY_ITEM_CHARS = 4000
MAX_LIBRARY_CHARS = 40000


# With retrieval, a long source arrives as its relevant passages (up to
# rag.PER_SOURCE_BUDGET) and the passages of all sources fill rag.LIBRARY_BUDGET.
RETRIEVED_ITEM_CHARS = 8000
RETRIEVED_LIBRARY_CHARS = 48000


def _clip_library(values, item_chars=MAX_LIBRARY_ITEM_CHARS, total_chars=MAX_LIBRARY_CHARS) -> list[str]:
    """Library items keep their content (a record's fields, a file's text), up
    to a per-item and a total budget: a 500-character cut left the assistant
    with little more than titles."""
    if not isinstance(values, list):
        return []
    out, total = [], 0
    for value in values[:MAX_LIST_ITEMS]:
        item = _clip(value, item_chars)
        if not item:
            continue
        item = item[: max(0, total_chars - total)]
        if not item:
            break
        out.append(item)
        total += len(item)
    return out


def build_context(context: dict) -> str:
    """Render the drafting context as plain text for the model."""
    if not isinstance(context, dict):
        context = {}
    lines = []
    if title := _clip(context.get("title"), 300):
        lines.append(f"Document title: {title}")
    if doc_type := _clip(context.get("document_type"), 50):
        lines.append(f"Document type: {doc_type}")
    if brief := _clip(context.get("brief")):
        lines.append(f"What the document must do: {brief}")
    requirements = context.get("requirements")
    requirement_lines = []
    if isinstance(requirements, list):
        for req in requirements[:MAX_LIST_ITEMS]:
            if not isinstance(req, dict):
                continue
            ref = _clip(req.get("ref_id"), 100)
            name = _clip(req.get("name"), 300)
            description = _clip(req.get("description"), 1000)
            requirement_lines.append(f"- {ref} {name}: {description}".rstrip(": "))
            if evidence := _clip(req.get("typical_evidence"), 1000):
                requirement_lines.append(f"  Typical evidence: {evidence}")
    if requirement_lines:
        lines.append("Requirements the document supports:")
        lines.extend(requirement_lines)
    if checklist := _clip_list(context.get("checklist")):
        lines.append("What the document should cover:")
        lines.extend(f"- {item}" for item in checklist)
    if earlier := _clip(context.get("earlier_session"), MAX_SUMMARY_CHARS):
        lines.append("What an earlier session on this document established:")
        lines.append(earlier)
    retrieved = bool(context.get("retrieved"))
    if library := _clip_library(
        context.get("library"),
        RETRIEVED_ITEM_CHARS if retrieved else MAX_LIBRARY_ITEM_CHARS,
        RETRIEVED_LIBRARY_CHARS if retrieved else MAX_LIBRARY_CHARS,
    ):
        lines.append("Platform records available as sources:")
        if retrieved:
            lines.append(
                "(A long source is given as its passages relevant to this request, "
                "marked \"Relevant passages\"; [page N] is the page they come from. "
                "Its other parts were not sent: if a fact you need is not in them, "
                "say which source to check rather than saying it is missing.)"
            )
        lines.extend(f"- {item}" for item in library)
    outline = context.get("outline")
    if isinstance(outline, list) and outline:
        lines.append("OUTLINE (the sections the draft will be written from):")
        for number, section in enumerate(outline[:MAX_LIST_ITEMS], 1):
            if not isinstance(section, dict):
                continue
            title = _clip(section.get("title"), 300)
            purpose = _clip(section.get("purpose"), 600)
            lines.append(f"{number}. {title}" + (f" — {purpose}" if purpose else ""))
    if draft := _clip(context.get("draft"), MAX_DRAFT_CHARS):
        lines.append("Current draft (Markdown):")
        lines.append(draft)
    elif isinstance(outline, list) and outline:
        lines.append("There is no draft yet.")
    return "\n".join(lines)


SUMMARY_SYSTEM_PROMPT = (
    "Summarise a conversation between a document author and the drafting "
    "assistant, for a new session that carries on the same document. Keep "
    "decisions taken, what was written or changed and from which library "
    "items, and open questions. At most 8 short bullet points, in the "
    "conversation's language. Plain text, no preamble."
)


def summarize_conversation(title: str, messages: list[dict], earlier: str = "") -> str:
    """A short summary of a session, carried over into the next one. Without
    the model (or when it fails) the last exchanges are kept as they are."""
    turns = [
        f"{'Assistant' if m.get('role') == 'assistant' else 'User'}: "
        f"{_clip(m.get('content'), 1200).strip()}"
        for m in messages
        if str(m.get("content") or "").strip()
    ][-MAX_MESSAGES:]
    if not turns:
        return _clip(earlier, MAX_SUMMARY_CHARS)
    text = "\n\n".join(turns)
    try:
        raw = get_llm_strict().generate(
            f"Session: {title}\n\n{text}",
            context=f"Summary carried into that session:\n{earlier}" if earlier else "",
            system_prompt=SUMMARY_SYSTEM_PROMPT,
            max_output_tokens=1500,
        )
        summary = str(raw or "").strip()
    except Exception:
        summary = ""
    if not summary:
        summary = "\n".join(f"- {t[:300]}" for t in turns[-6:])
    return summary[:MAX_SUMMARY_CHARS]


def chat(messages, context) -> dict:
    """Answer the latest user message, given the conversation and the draft.

    Returns {"reply": str, "draft": str | None, "sources": [library names]}:
    an edit that adds content no library item backs is refused. "draft" is the whole updated
    document when the user asked to change it, otherwise None.
    """
    if not isinstance(messages, list) or not messages:
        raise AssistInputError("messages must be a non-empty list.")
    turns = []
    for message in messages[-MAX_MESSAGES:]:
        if not isinstance(message, dict):
            continue
        role = "Assistant" if message.get("role") == "assistant" else "User"
        content = _clip(message.get("content"), MAX_MESSAGE_CHARS).strip()
        if content:
            turns.append(f"{role}: {content}")
    if not turns or not turns[-1].startswith("User:"):
        raise AssistInputError("The last message must come from the user.")
    current = str((context or {}).get("draft") or "") if isinstance(context, dict) else ""
    # The model sees at most MAX_DRAFT_CHARS of the draft: a longer one could
    # come back cut, so it is never replaced from here.
    can_edit = bool(current.strip()) and len(current) <= MAX_DRAFT_CHARS
    outline_now = (context or {}).get("outline") if isinstance(context, dict) else None
    can_outline = not current.strip() and isinstance(outline_now, list) and bool(outline_now)
    prompt = "Conversation so far:\n" + "\n\n".join(turns) + "\n\nAssistant:"
    budget = edit_output_tokens(current) if can_edit else unattended_max_output_tokens()
    llm = get_llm_strict()
    ask = lambda tokens: llm.generate(  # noqa: E731
        prompt,
        context=build_context(context),
        schema=CHAT_SCHEMA,
        system_prompt=CHAT_SYSTEM_PROMPT,
        max_output_tokens=tokens,
    )
    try:
        raw = ask(budget)
    except TruncatedCompletion:
        # Once more with twice the room before giving up.
        raw = ask(min(budget * 2, MAX_EDIT_OUTPUT_TOKENS))
    answer = parse_chat(raw, can_edit, can_outline)
    if answer.pop("wanted_edit", False) and not can_edit and not answer.get("outline"):
        # It "wrote" text with no draft to put it in: never claim it did.
        last = next((m.get("content", "") for m in reversed(messages) if isinstance(m, dict)), "")
        arabic = any("\u0600" <= ch <= "\u06ff" for ch in str(last))
        return {"reply": NO_DRAFT_YET_REPLY["ar" if arabic else "en"], "draft": None, "sources": []}
    answer["sources"] = real_sources(answer.get("sources"), context)
    if answer["draft"] and _same_text(answer["draft"], current):
        answer["draft"] = None
    if (
        answer["draft"]
        and _letters(current) >= 40
        and _is_arabic(answer["draft"]) != _is_arabic(current)
    ):
        # A translation: that is the Translate button's job, never the chat's.
        arabic = _is_arabic(current)
        return {"reply": USE_TRANSLATE_REPLY["ar" if arabic else "en"], "draft": None, "sources": []}
    if (
        answer["draft"]
        and answer.get("kind") == "content"
        and _added_content(current, answer["draft"])
        and not answer["sources"]
    ):
        last = next((m.get("content", "") for m in reversed(messages) if isinstance(m, dict)), "")
        arabic = any("\u0600" <= ch <= "\u06ff" for ch in str(last))
        answer = {"reply": NO_SOURCE_REPLY["ar" if arabic else "en"], "draft": None, "sources": []}
    return answer


# An edit returns the whole draft as an escaped JSON string next to the reply.
# Words are a poor measure for Arabic (several tokens a word), so the budget
# follows the characters: about one token for every two, plus room for the
# reply and for what the edit adds.
EDIT_HEADROOM_TOKENS = 3072
MAX_EDIT_OUTPUT_TOKENS = 32768


def edit_output_tokens(draft: str) -> int:
    return min(
        MAX_EDIT_OUTPUT_TOKENS,
        max(unattended_max_output_tokens(), len(draft) // 2 + EDIT_HEADROOM_TOKENS),
    )


NO_DRAFT_YET_REPLY = {
    "en": "There is no draft yet, so there is nothing to write this into. Click "
    "Write draft to write the sections from the outline; you can then ask me to "
    "change any section.",
    "ar": "لا توجد مسودة بعد، فلا يوجد نص أكتب فيه. اضغط «اكتب مسودة» لكتابة "
    "الأقسام من المخطط، ثم اطلب مني تعديل أي قسم.",
}


def parse_chat(raw, can_edit=True, can_outline=False) -> dict:
    """Read the model's {reply, draft, outline}; plain text is taken as the reply."""
    text = str(raw or "").strip()
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return {"reply": text, "draft": None, "sources": [], "outline": None, "kind": "content"}
    reply = str(data.get("reply") or "").strip()
    # A draft counts only when the model says it is editing: an answer never
    # changes the document, even if a draft came with it.
    editing = str(data.get("action") or "").strip().lower() == "edit"
    draft = str(data.get("draft") or "").strip() if can_edit and editing else ""
    # Models sometimes fence the whole document.
    if draft.startswith("```"):
        draft = draft.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    sources = data.get("sources")
    sources = [str(s) for s in sources if s] if isinstance(sources, list) else []
    outline = None
    if can_outline and str(data.get("action") or "").strip().lower() == "outline":
        items = data.get("outline")
        if isinstance(items, list):
            outline = [
                {
                    "title": str(s.get("title") or "").strip()[:300],
                    "purpose": str(s.get("purpose") or "").strip()[:600],
                }
                for s in items
                if isinstance(s, dict) and str(s.get("title") or "").strip()
            ][:MAX_LIST_ITEMS] or None
    kind = str(data.get("kind") or "").strip().lower()
    if kind not in {"structure", "content", "writing"}:
        kind = "content"  # unknown: treated as facts, which need a source
    return {
        "reply": reply,
        "draft": draft or None,
        "sources": sources,
        "outline": outline,
        "kind": kind,
        "wanted_edit": editing and not can_edit,
    }


def translate(content, target_locale) -> str:
    """Translate a Markdown draft into another language, keeping its structure."""
    content = str(content or "")
    if not content.strip():
        raise AssistInputError("There is nothing to translate.")
    if len(content) > MAX_TRANSLATE_CHARS:
        raise AssistInputError(
            f"The draft is too long to translate at once ({MAX_TRANSLATE_CHARS} characters at most)."
        )
    language = LANGUAGE_NAMES.get(str(target_locale or ""))
    if not language:
        raise AssistInputError("Unsupported target language.")
    return (
        get_llm_strict()
        .generate(
            content,
            system_prompt=TRANSLATE_SYSTEM_PROMPT.format(language=language),
            # Arabic runs longer than English in tokens; leave room for it.
            max_output_tokens=words_to_output_tokens(len(content.split()) * 2),
        )
        .strip()
    )


# --------------------------------------------------------------------------- #
# Plan it: the proposed outline
# --------------------------------------------------------------------------- #

MAX_SECTIONS = 14
ORIGINS = ("template", "requirement")

OUTLINE_SYSTEM_PROMPT = """\
You plan an evidence document in a governance, risk and compliance platform. \
An auditor will read it to decide whether the organization meets the \
requirements in the context. Propose its sections, in order, before anyone \
writes it.

You get, besides the context:
- TEMPLATE SECTIONS: the organization's document template. When present, \
keep each of its sections, in its order, with origin "template".
- The requirements, and "What the document should cover". Every item there \
must land in a section. When no template section fits an item, add a \
section for it with origin "requirement". Add only sections the \
requirements need: no generic boilerplate.

For each section return:
- "title": short, in {language}.
- "purpose": one sentence in {language}: what the reader will find there.
- "origin": template or requirement, as above.
- "ref_ids": the requirement codes the section serves, exactly as given \
(empty when none).
- "sources": the names, exactly as listed under "Platform records available \
as sources", of the records the section can be written from. Leave it empty \
when no listed record backs the section: the author will then be asked to \
supply one. Never invent a source.

At most {max_sections} sections. Do not invent laws, standards, names or \
numbers that are not in the context."""

OUTLINE_SCHEMA = {
    "type": "object",
    "properties": {
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "purpose": {"type": "string"},
                    "origin": {"type": "string", "enum": list(ORIGINS)},
                    "ref_ids": {"type": "array", "items": {"type": "string"}},
                    "sources": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "purpose", "origin", "ref_ids", "sources"],
            },
        }
    },
    "required": ["sections"],
}


def _language(locale) -> str:
    language = LANGUAGE_NAMES.get(str(locale or ""))
    if not language:
        raise AssistInputError("Unsupported language.")
    return language


def _section_lines(sections, detail_key) -> list[str]:
    out = []
    for entry in sections[:MAX_LIST_ITEMS] if isinstance(sections, list) else []:
        if isinstance(entry, dict):
            title = _clip(entry.get("title"), 200).strip()
            detail = _clip(entry.get(detail_key), 300).strip()
        else:
            title, detail = _clip(entry, 200).strip(), ""
        if title:
            out.append(f"- {title}: {detail}" if detail else f"- {title}")
    return out


def outline_request(context, template_sections, locale) -> dict:
    """Everything the outline call needs, so it can be tested without a model."""
    language = _language(locale)
    parts = [build_context(context)]
    template = _section_lines(template_sections, "description")
    parts.append("TEMPLATE SECTIONS:\n" + ("\n".join(template) if template else "(none)"))
    return {
        "prompt": "Propose the sections of this document.",
        "context": "\n\n".join(parts),
        "system_prompt": OUTLINE_SYSTEM_PROMPT.format(
            language=language, max_sections=MAX_SECTIONS
        ),
        "schema": OUTLINE_SCHEMA,
    }


def parse_outline(raw, context) -> list[dict]:
    """Well-formed sections only. Requirement codes and sources the context does
    not list are dropped, so a section backed by an invented record shows as
    having no source."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise AssistInputError("The AI answer could not be read. Try again.")
    context = context if isinstance(context, dict) else {}
    known_refs = {
        str(r.get("ref_id"))
        for r in context.get("requirements") or []
        if isinstance(r, dict) and r.get("ref_id")
    }
    library = _clip_list(context.get("library"))

    def source_ok(name: str) -> bool:
        # Library lines read "Kind: name - text"; the model may quote any part.
        return any(name in line for line in library)

    out = []
    for item in (data.get("sections") or []) if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        title = _clip(item.get("title"), 200).strip()
        if not title:
            continue
        origin = item.get("origin") if item.get("origin") in ORIGINS else "requirement"
        out.append(
            {
                "title": title,
                "purpose": _clip(item.get("purpose"), 400).strip(),
                "origin": origin,
                "ref_ids": [
                    str(r) for r in item.get("ref_ids") or [] if str(r) in known_refs
                ][:10],
                "sources": [
                    _clip(s, 300).strip()
                    for s in item.get("sources") or []
                    if isinstance(s, str) and s.strip() and source_ok(s.strip())
                ][:10],
            }
        )
        if len(out) >= MAX_SECTIONS:
            break
    return out


def outline(context, template_sections=None, locale="en") -> list[dict]:
    """Ask the model for the document's sections."""
    request = outline_request(context, template_sections, locale)
    llm = get_llm_strict()
    sections = []
    # The model now and then answers with no sections at all: ask once more.
    for _ in range(2):
        raw = llm.generate(
            request["prompt"],
            context=request["context"],
            schema=request["schema"],
            system_prompt=request["system_prompt"],
        )
        sections = parse_outline(raw, context)
        if sections:
            break
    if not sections:
        raise AssistInputError("The AI proposed no sections. Try again.")
    return sections


# --------------------------------------------------------------------------- #
# Write a draft
# --------------------------------------------------------------------------- #

PLACEHOLDER = "_✎"

DRAFT_SYSTEM_PROMPT = """\
You write an evidence document for a governance, risk and compliance team, in \
{language}, as Markdown. An auditor will read it to decide whether the \
organization meets the requirements in the context.

- Start with "# " and the document title, then one "## " heading per section \
of the OUTLINE, in its order and with its titles. Add nothing outside them.
- Under each heading write what its purpose says, from the section's sources. \
Write as the organization, as a finished document, not as advice.
- {no_source_names_rule}
- A section whose sources are "none" stays empty: write only one line under \
its heading that starts with "{placeholder} " and says what source the \
author must add.
- State facts about the organization only when the context gives them. Where \
the author must supply something (a name, a date, a decision number, a \
record), write one line that starts with "{placeholder} " and says exactly \
what to supply. Never invent names, dates, numbers, laws or standards.
- {blank_fields_rule}
- Cite requirement codes as given where a section answers them.
- Style: {style}
Return only the Markdown, with no preamble."""


def _outline_lines(sections) -> list[str]:
    out = []
    for s in sections[:MAX_SECTIONS] if isinstance(sections, list) else []:
        if not isinstance(s, dict):
            continue
        title = _clip(s.get("title"), 200).strip()
        if not title:
            continue
        line = f"{len(out) + 1}. {title}"
        if purpose := _clip(s.get("purpose"), 400).strip():
            line += f": {purpose}"
        refs = [_clip(r, 100) for r in s.get("ref_ids") or [] if r][:10]
        sources = [_clip(r, 300) for r in s.get("sources") or [] if r][:10]
        if refs:
            line += f" [requirements: {', '.join(refs)}]"
        line += f" [sources: {'; '.join(sources)}]" if sources else " [sources: none]"
        out.append(line)
    return out


def draft_request(context, sections, locale="en", style="", words=800) -> dict:
    language = _language(locale)
    lines = _outline_lines(sections)
    if not lines:
        raise AssistInputError("The outline has no sections.")
    try:
        words = max(200, min(int(words or 800), 4000))
    except (TypeError, ValueError):
        words = 800
    return {
        "prompt": "Write the document.",
        "context": build_context(context) + "\n\nOUTLINE:\n" + "\n".join(lines),
        "system_prompt": DRAFT_SYSTEM_PROMPT.format(
            language=language,
            placeholder=PLACEHOLDER,
            no_source_names_rule=NO_SOURCE_NAMES_RULE,
            blank_fields_rule=BLANK_FIELDS_RULE,
            style=_clip(style, 500).strip() or "Formal, clear and concise.",
        ),
        # Arabic runs longer than English in tokens.
        "max_output_tokens": words_to_output_tokens(words * (2 if locale == "ar" else 1)),
    }


def draft(context, sections, locale="en", style="", words=800) -> str:
    """Write the first draft from the approved outline."""
    request = draft_request(context, sections, locale, style, words)
    text = (
        get_llm_strict()
        .generate(
            request["prompt"],
            context=request["context"],
            system_prompt=request["system_prompt"],
            max_output_tokens=request["max_output_tokens"],
        )
        .strip()
    )
    # Models sometimes fence the whole answer.
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    if not text:
        raise AssistInputError("The AI returned an empty draft. Try again.")
    return text


# --------------------------------------------------------------------------- #
# Uploads: index a file into text the drafting AI can use
# --------------------------------------------------------------------------- #

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_INDEX_CHARS = 300000
# What one insert or "Add source" request sends of its source (retrieval sends
# the relevant passages of a longer one).
MAX_INSERT_SOURCE_CHARS = 60000
TEXT_EXTENSIONS = (".txt", ".md", ".markdown", ".csv", ".json", ".xml", ".yaml", ".yml")


_ARABIC = re.compile(r"[؀-ۿ]")
_LATIN = re.compile(r"[A-Za-z]")
# Letters NFKC turns Arabic glyph forms into, mapped to the Arabic ones
# (PDF fonts often use the Persian/Urdu shapes for heh and yeh).
_ARABIC_LETTERS = str.maketrans({"ھ": "ه", "ہ": "ه", "ی": "ي"})
_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")


def fix_rtl_pdf_text(text: str) -> str:
    """PDF text extraction returns Arabic as drawn: glyph forms (e.g. "ﺗﻔﺎﺻﯾل")
    in visual order, words right to left. Turn it back into readable text:
    plain letters, and the words of mainly-Arabic lines in reading order."""
    import unicodedata

    text = unicodedata.normalize("NFKC", text).translate(_ARABIC_LETTERS)
    out = []
    for line in text.split("\n"):
        if len(_ARABIC.findall(line)) > len(_LATIN.findall(line)):
            # Brackets are words of their own, so "[field]" cells reverse whole.
            tokens = re.sub(r"([\[\](){}])", r" \1 ", line).split()
            tokens = [
                # Punctuation drawn before a word belongs after it.
                re.sub(r"^([:.,،؛]+)(.+)$", r"\2\1", tok)
                for tok in reversed(tokens)
            ]
            line = " ".join(tokens).translate(_MIRROR)
            line = re.sub(r"([\[({])\s+", r"\1", line)
            line = re.sub(r"\s+([\])}])", r"\1", line)
        out.append(line)
    return "\n".join(out)


def index_file(upload) -> dict:
    """Extract the text of an uploaded PDF, Word or text file. PDF pages are
    marked ``[page N]`` so an insert can cite the page it used.
    Returns ``{"text", "pages", "chars"}``."""
    name = (getattr(upload, "name", "") or "").lower()
    if not upload or getattr(upload, "size", 0) == 0:
        raise AssistInputError("The file is empty.")
    if upload.size > MAX_UPLOAD_BYTES:
        raise AssistInputError("The file is too large to index (15 MB at most).")
    pages = 0
    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError:
            raise AssistInputError("PDF indexing is not available on this server.")

        try:
            reader = PdfReader(upload)
            parts = []
            for number, page in enumerate(reader.pages, start=1):
                text = fix_rtl_pdf_text(page.extract_text() or "").strip()
                if text:
                    parts.append(f"[page {number}]\n{text}")
            pages = len(reader.pages)
        except Exception:
            raise AssistInputError("The PDF could not be read.")
        text = "\n\n".join(parts)
    elif name.endswith(".docx"):
        import docx

        try:
            document = docx.Document(upload)
        except Exception:
            raise AssistInputError("The Word file could not be read.")
        lines = [p.text for p in document.paragraphs if p.text.strip()]
        for table in document.tables:
            for row in table.rows:
                lines.append(" | ".join(cell.text.strip() for cell in row.cells))
        text = "\n".join(lines)
    elif name.endswith(TEXT_EXTENSIONS):
        text = upload.read().decode("utf-8", errors="replace")
    else:
        raise AssistInputError("Only PDF, Word (.docx) and text files can be indexed.")
    text = text.strip()
    if not text:
        raise AssistInputError(
            "No text was found in the file (a scanned PDF needs OCR first)."
        )
    return {"text": text[:MAX_INDEX_CHARS], "pages": pages, "chars": len(text)}


# --------------------------------------------------------------------------- #
# Insert as: a table, chart, brief or summary of one source
# --------------------------------------------------------------------------- #

INSERT_FORMATS = {
    "table": (
        "a Markdown table that fits the section, for example levels and their "
        "owners. Use a header row and keep cells short."
    ),
    "chart": (
        "the data for one bar chart: a short title, 2 to 12 labels and one "
        "number per label, with the unit. In \"markdown\" write one sentence "
        "that says what the chart shows."
    ),
    "brief": "one paragraph of at most 120 words.",
    "summary": "3 to 6 Markdown bullet points with the key points.",
    "section": (
        "the body of the section in Markdown: one to three short paragraphs, "
        "with bullet points where they help. No heading. When CURRENT SECTION "
        "TEXT is given, return the whole section rewritten: keep what it says, "
        "drop its guidance lines (starting with ✎), and add or correct the "
        "content from SOURCE; the current text counts as a source too."
    ),
}

INSERT_SYSTEM_PROMPT = """\
You turn one source into content for one section of a compliance document, \
in {language}. The author will review it before it enters the document.

Write {shape}

- Use only SOURCE. Do not add facts, numbers or names that are not in it.
- {blank_fields_rule}
- {no_source_names_rule}
- Keep what the SECTION is about; skip the rest of the source.
- When SOURCE marks pages ("[page N]"), set "citation" to the page(s) you \
used, as "page N" or "pages N-M"; otherwise leave it empty.
- If SOURCE has nothing for this section, say so in one sentence in \
"markdown" and leave the chart empty."""

INSERT_SCHEMA = {
    "type": "object",
    "properties": {
        "markdown": {"type": "string"},
        "citation": {"type": "string"},
        "chart": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "unit": {"type": "string"},
                "labels": {"type": "array", "items": {"type": "string"}},
                "values": {"type": "array", "items": {"type": "number"}},
            },
        },
    },
    "required": ["markdown", "citation"],
}


def insert_request(source, fmt, section, context, locale="en") -> dict:
    if fmt not in INSERT_FORMATS:
        raise AssistInputError("Unknown insert format.")
    language = _language(locale)
    source = source if isinstance(source, dict) else {}
    text = _clip(source.get("text"), MAX_INSERT_SOURCE_CHARS).strip()
    name = _clip(source.get("name"), 300).strip()
    if not text and not name:
        raise AssistInputError("The source has no content to insert.")
    parts = [
        f"SECTION: {_clip(section, 300).strip() or '(the document as a whole)'}",
        f"SOURCE ({_clip(source.get('kind'), 50) or 'file'}: {name}):\n{text or '(only its name is known)'}",
        "DOCUMENT CONTEXT:\n" + build_context({**(context or {}), "draft": "", "library": [], "section_text": ""}),
    ]
    current = _clip((context or {}).get("section_text"), MAX_INSERT_SOURCE_CHARS).strip()
    if fmt == "section" and current:
        parts.insert(1, f"CURRENT SECTION TEXT:\n{current}")
    return {
        "prompt": f"Write the {fmt} for the section.",
        "context": "\n\n".join(parts),
        "system_prompt": INSERT_SYSTEM_PROMPT.format(
            language=language,
            shape=INSERT_FORMATS[fmt],
            blank_fields_rule=BLANK_FIELDS_RULE,
            no_source_names_rule=NO_SOURCE_NAMES_RULE,
        ),
        "schema": INSERT_SCHEMA,
    }


def parse_insert(raw, fmt) -> dict:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise AssistInputError("The AI answer could not be read. Try again.")
    if not isinstance(data, dict):
        raise AssistInputError("The AI answer could not be read. Try again.")
    out = {
        "markdown": _clip(data.get("markdown"), 20000).strip(),
        "citation": _clip(data.get("citation"), 100).strip(),
        "chart": None,
    }
    chart = data.get("chart") if fmt == "chart" else None
    if isinstance(chart, dict):
        labels = [_clip(x, 60) for x in chart.get("labels") or []][:12]
        values = []
        for v in chart.get("values") or []:
            try:
                values.append(float(v))
            except (TypeError, ValueError):
                values.append(0.0)
        n = min(len(labels), len(values))
        if n:
            out["chart"] = {
                "title": _clip(chart.get("title"), 200),
                "unit": _clip(chart.get("unit"), 30),
                "labels": labels[:n],
                "values": values[:n],
            }
    if not out["markdown"] and not out["chart"]:
        raise AssistInputError("The AI returned nothing to insert. Try again.")
    return out


def insert(source, fmt, section="", context=None, locale="en") -> dict:
    """One source as a table, chart, brief or summary for a section."""
    request = insert_request(source, fmt, section, context, locale)
    raw = get_llm_strict().generate(
        request["prompt"],
        context=request["context"],
        schema=request["schema"],
        system_prompt=request["system_prompt"],
    )
    return parse_insert(raw, fmt)


# --- Ask AI about a selection ---------------------------------------------------
# The selected-text toolbar: the same AI options as the AI tab, scoped to the
# selection, with chosen library items as the only context.

SELECTION_ACTIONS = ("continue", "rewrite", "ask")
REWRITE_STYLES = {
    "clearer": "Make it clearer and easier to follow.",
    "shorter": "Make it shorter. Keep every fact.",
    "longer": "Expand it, using only facts from the selection and the library items.",
    "formal": "Make it more formal, in the register of official correspondence.",
    "plain": "Use plain language: short sentences, everyday words.",
    "grammar": "Fix spelling, grammar and punctuation only.",
}
MAX_SELECTION_CHARS = 6000

SELECTION_SYSTEM_PROMPT = """\
You help an author edit one passage of a compliance document. Answer in the \
language of SELECTION (Arabic or English), and keep its formatting \
(Markdown).

{task}

- Use only SELECTION and LIBRARY ITEMS. Do not add facts, numbers or names \
that are in neither.
- {blank_fields_rule}
- Return only the text, without comments or quotation marks."""

SELECTION_TASKS = {
    "continue": "Write the text that continues SELECTION: one or two short "
    "paragraphs that follow on from it. Do not repeat SELECTION.",
    "rewrite": "Rewrite SELECTION. {style} Return the replacement for SELECTION.",
    "ask": "Apply the author's INSTRUCTION to SELECTION and return the "
    "replacement for SELECTION.",
}

SELECTION_SCHEMA = {
    "type": "object",
    "properties": {"markdown": {"type": "string"}},
    "required": ["markdown"],
}


def selection_request(selection, action, style="", instruction="", context=None) -> dict:
    if action not in SELECTION_ACTIONS:
        raise AssistInputError("Unknown action.")
    text = _clip(selection, MAX_SELECTION_CHARS).strip()
    if not text:
        raise AssistInputError("Select some text first.")
    if action == "rewrite" and style not in REWRITE_STYLES:
        raise AssistInputError("Unknown rewrite style.")
    instruction = _clip(instruction, 1000).strip()
    if action == "ask" and not instruction:
        raise AssistInputError("Say what to do with the selection.")
    context = context if isinstance(context, dict) else {}
    library = _clip_library(context.get("library"))
    parts = [f"SELECTION:\n{text}"]
    if instruction:
        parts.append(f"INSTRUCTION: {instruction}")
    parts.append("LIBRARY ITEMS:\n" + ("\n\n".join(library) if library else "(none)"))
    if context.get("title"):
        parts.append(f"DOCUMENT: {_clip(context.get('title'), 300)}")
    task = SELECTION_TASKS[action].format(style=REWRITE_STYLES.get(style, ""))
    return {
        "prompt": instruction or task,
        "context": "\n\n".join(parts),
        "system_prompt": SELECTION_SYSTEM_PROMPT.format(
            task=task, blank_fields_rule=BLANK_FIELDS_RULE
        ),
        "schema": SELECTION_SCHEMA,
    }


def parse_selection(raw) -> str:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise AssistInputError("The AI answer could not be read. Try again.")
    markdown = _clip(data.get("markdown") if isinstance(data, dict) else "", 20000).strip()
    if not markdown:
        raise AssistInputError("The AI returned nothing. Try again.")
    return markdown


def selection(selection_text, action, style="", instruction="", context=None) -> str:
    """Continue, rewrite or apply an instruction to the selected text."""
    request = selection_request(selection_text, action, style, instruction, context)
    raw = get_llm_strict().generate(
        request["prompt"],
        context=request["context"],
        schema=request["schema"],
        system_prompt=request["system_prompt"],
    )
    return parse_selection(raw)
