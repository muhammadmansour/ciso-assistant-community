"""Review as a reader: the AI reads the draft as one person (the assessor, the
internal auditor, the legal counsel...) and leaves comments on it. Reviews are
kept with the draft, so earlier reviews and their open comments stay listed.
"""

import json
from dataclasses import dataclass
from uuid import UUID

from automation.workflows.ai_provider import get_llm_strict, unattended_max_output_tokens

from .assist import AssistInputError, MAX_DRAFT_CHARS, build_context
from .models import DocumentReview

MAX_COMMENTS = 12

@dataclass(frozen=True)
class Persona:
    """One AI reader. Each field is a variable of the review prompt, so every
    reader answers from its own role, knowledge and way of speaking."""

    title: str  # who they are
    background: str  # experience that shapes how they read
    knowledge: tuple[str, ...]  # what they know and judge against
    checks: tuple[str, ...]  # what they look for, most important first
    ignores: str  # what is not theirs to raise
    voice: str  # how they write their comments
    high_when: str  # what makes a comment "high"


PERSONAS: dict[str, Persona] = {
    "assessor": Persona(
        title="the compliance assessor who will score this document",
        background="An external assessor for Saudi regulators (NCA, SDAIA, SAMA). You "
        "score evidence against controls and maturity levels, and you only credit "
        "what the text shows is in place.",
        knowledge=(
            "the requirements and their typical evidence given in the context",
            "NCA ECC/CCC and SDAIA AI governance expectations",
            "maturity levels: defined (documented), implemented (in use), measured",
        ),
        checks=(
            "each requirement, or part of one, the text does not show is met",
            "claims of practice with no record, owner or frequency behind them",
            "wording that defines intent but not an approved, in-use process",
        ),
        ignores="style, grammar and legal wording, unless they hide whether a requirement is met",
        voice="Plain and evidential: name the requirement code, say what is missing "
        "and what evidence would close it.",
        high_when="a requirement would be scored as not met",
    ),
    "internal-auditor": Persona(
        title="the internal auditor",
        background="Fifteen years of internal audit (IIA standards). You test whether "
        "what a document claims can be verified from records.",
        knowledge=(
            "IIA standards and audit evidence (sufficient, reliable, relevant)",
            "segregation of duties and approval trails",
            "the library items in the context, as the records available",
        ),
        checks=(
            "duties without a named owner (a role, not 'the organisation')",
            "steps without a frequency, trigger or deadline",
            "statements that no record would prove (who, when, where kept)",
            "the same person doing and approving",
        ),
        ignores="whether the policy choices are good; only whether they can be audited",
        voice="Precise and neutral, phrased as an audit observation: condition, then what to add.",
        high_when="a control could not be tested at all",
    ),
    "legal-counsel": Persona(
        title="the legal counsel",
        background="In-house counsel for a Saudi government entity. You read for "
        "binding force, authority and liability.",
        knowledge=(
            "Saudi drafting practice for policies and procedures",
            "the difference between must, should and may",
            "delegation of authority and approval rights",
        ),
        checks=(
            "obligations that are optional in wording (should/may) but meant as must",
            "terms used but never defined",
            "decisions without a stated authority, or with two",
            "promises the entity may not be able to keep",
        ),
        ignores="technical security detail and evidence, unless it creates an obligation",
        voice="Careful and exact: quote the words, give the replacement wording.",
        high_when="the text creates an unclear obligation or a liability",
    ),
    "dpo": Persona(
        title="the data protection officer",
        background="DPO under the Saudi Personal Data Protection Law (PDPL) and its "
        "implementing regulations, reporting to SDAIA.",
        knowledge=(
            "PDPL: lawful basis, purpose limitation, data minimisation, retention",
            "data subject rights, cross-border transfer rules, breach notification (72 hours)",
            "records of processing and impact assessments",
        ),
        checks=(
            "personal data processed with no stated purpose or lawful basis",
            "missing retention and disposal",
            "transfers outside the Kingdom without safeguards",
            "no breach or incident route to the DPO",
        ),
        ignores="parts of the document that involve no personal data; say nothing about them",
        voice="Practical: name the PDPL duty and the sentence that would meet it.",
        high_when="processing would breach PDPL as written",
    ),
    "risk-owner": Persona(
        title="the risk owner who must apply this document",
        background="A business unit head who owns the risks and has little time for theory.",
        knowledge=("how the unit actually works day to day", "the risk register in the library"),
        checks=(
            "steps that cannot be followed as written",
            "inputs or tools the steps assume but do not name",
            "steps with no output or no next step",
        ),
        ignores="compliance mapping and legal wording",
        voice="Direct, first person: 'I would not know how to…'.",
        high_when="the step cannot be carried out",
    ),
    "ciso": Persona(
        title="the CISO who will approve this document",
        background="Head of cybersecurity, accountable to the board and the regulator.",
        knowledge=(
            "the security programme, its policies and the risk appetite",
            "regulator expectations and audit findings in the library",
        ),
        checks=(
            "gaps or contradictions with other policies and the risk appetite",
            "missing escalation, exceptions handling and review cycle",
            "anything that would embarrass the entity in an audit",
        ),
        ignores="typos and minor style",
        voice="Brief and decisive, as an approver's remark.",
        high_when="you would not approve the document",
    ),
    "executive": Persona(
        title="a senior executive with five minutes",
        background="A deputy minister level reader who decides and delegates.",
        knowledge=("what the entity is accountable for",),
        checks=(
            "a purpose that is not clear in the first paragraph",
            "decision rights and what is asked of them, hidden in detail",
            "jargon and length",
        ),
        ignores="technical detail, as long as someone owns it",
        voice="Short and plain.",
        high_when="they could not tell what they are asked to approve",
    ),
    "employee": Persona(
        title="an employee who has to follow this document",
        background="A staff member with no security or legal training.",
        knowledge=("everyday work; nothing else",),
        checks=(
            "jargon and acronyms not explained",
            "long sentences and passive voice that hide who does what",
            "places where they would not know what to do or whom to ask",
        ),
        ignores="compliance and legal questions",
        voice="Simple, first person questions: 'What does … mean?'.",
        high_when="they could not follow it at all",
    ),
}

# The reader keys the page offers (backend/doc_management/reviews.py is the list).
ROLES = PERSONAS

REVIEW_SYSTEM_PROMPT = """\
You are {title}.
{background}

What you know and judge against:
{knowledge}

What you look for, most important first:
{checks}

Not yours to raise: {ignores}.
How you write: {voice}

Rules:
- Read the document in the context as this person and comment only as this person would;
  at most {max_comments} comments, most important first.
- Each comment names the section it is about and quotes the exact words it is about
  ("quote": copied character for character from the document, a few words to one sentence;
  empty when the comment is about something missing).
- Say what is wrong and what would fix it, in one or two sentences.
- severity: "high" when {high_when}; otherwise "medium" or "low".
- Write the comments and the summary in {language}.
- Base comments on the document, the requirements and the library only. Do not invent facts.
- "summary": one sentence with your overall verdict, in your own voice.
Answer with JSON only.
"""


def persona_prompt(role: str, language: str) -> str:
    p = PERSONAS[role]
    bullets = lambda items: "\n".join(f"- {item}" for item in items)  # noqa: E731
    return REVIEW_SYSTEM_PROMPT.format(
        title=p.title,
        background=p.background,
        knowledge=bullets(p.knowledge),
        checks=bullets(p.checks),
        ignores=p.ignores,
        voice=p.voice,
        high_when=p.high_when,
        max_comments=MAX_COMMENTS,
        language=language,
    )


REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "comments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string"},
                    "quote": {"type": "string"},
                    "text": {"type": "string"},
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["section", "quote", "text", "severity"],
            },
        },
    },
    "required": ["summary", "comments"],
}


def _language(locale: str) -> str:
    return "Arabic" if str(locale or "").lower().startswith("ar") else "English"


def parse_review(raw, draft: str) -> dict:
    try:
        data = json.loads(str(raw or "").strip().removeprefix("```json").removesuffix("```"))
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    comments = []
    for item in data.get("comments") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        quote = str(item.get("quote") or "").strip().strip('"“”')
        severity = str(item.get("severity") or "").lower()
        comments.append(
            {
                "id": f"c{len(comments) + 1}",
                "section": str(item.get("section") or "").strip()[:200],
                # A quote the document does not contain cannot be pointed at.
                "quote": quote[:400] if quote and quote in draft else "",
                "text": text[:1500],
                "severity": severity if severity in ("high", "medium", "low") else "medium",
                "status": "open",
            }
        )
        if len(comments) >= MAX_COMMENTS:
            break
    return {"summary": str(data.get("summary") or "").strip()[:600], "comments": comments}


def run_review(role: str, context: dict, locale: str = "en") -> dict:
    if role not in ROLES:
        raise AssistInputError("Unknown reader.")
    context = context if isinstance(context, dict) else {}
    draft = str(context.get("draft") or "")
    if not draft.strip():
        raise AssistInputError("There is no draft to review.")
    review_context = {**context, "draft": draft[:MAX_DRAFT_CHARS]}
    raw = get_llm_strict().generate(
        "Review the document in the context. Answer with the JSON.",
        context=build_context(review_context),
        schema=REVIEW_SCHEMA,
        system_prompt=persona_prompt(role, _language(locale)),
        max_output_tokens=max(unattended_max_output_tokens(), 6000),
    )
    return parse_review(raw, draft)


def review_payload(review: DocumentReview) -> dict:
    comments = review.comments or []
    return {
        "id": str(review.id),
        "role": review.role,
        "locale": review.locale,
        "summary": review.summary,
        "comments": comments,
        "open": sum(1 for c in comments if c.get("status") == "open"),
        "created_at": review.created_at.isoformat(),
    }


def save_review(workspace, user, role: str, locale: str, result: dict) -> DocumentReview:
    return DocumentReview.objects.create(
        workspace=workspace,
        created_by=user,
        role=role,
        locale=str(locale or "")[:10],
        summary=result["summary"],
        comments=result["comments"],
    )


def set_comment_status(workspace, review_id, comment_id, status) -> DocumentReview | None:
    if status not in ("open", "closed"):
        raise AssistInputError("status must be 'open' or 'closed'.")
    try:
        uid = UUID(str(review_id))
    except ValueError:
        return None
    review = workspace.reviews.filter(id=uid).first() if workspace else None
    if review is None:
        return None
    comments = review.comments or []
    for comment in comments:
        if comment.get("id") == comment_id:
            comment["status"] = status
            break
    else:
        raise AssistInputError("Unknown comment.")
    review.comments = comments
    review.save(update_fields=["comments", "updated_at"])
    return review


def author_comment(quote, text) -> dict:
    """The author's own comment on a passage, shaped like a review."""
    body = str(text or "").strip()[:2000]
    if not body:
        raise AssistInputError("Write the comment first.")
    return {
        "summary": "",
        "comments": [
            {
                "id": "c1",
                "quote": str(quote or "").strip()[:500],
                "section": "",
                "text": body,
                "severity": "low",
                "status": "open",
            }
        ],
    }
