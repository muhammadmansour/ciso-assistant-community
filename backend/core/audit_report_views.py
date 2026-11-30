import io

from django.conf import settings
from django.db.models import Prefetch, Q
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import get_language, get_language_bidi, gettext_noop, override
from django.utils.translation import gettext as _
from openpyxl import Workbook
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.evidence_report_views import _assessment_choices
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    Finding,
    FindingsAssessment,
    RequirementAssessment,
)
from core.nca_ecc_report_views import _accessible_ids

RESULT_KEYS = ["compliant", "partially_compliant", "non_compliant", "not_applicable"]
RESULT_ABBR = {
    "compliant": "I",
    "partially_compliant": "PI",
    "non_compliant": "NI",
    "not_applicable": "N/A",
    "not_assessed": "—",
}
SEVERITIES = [
    {"value": 4, "key": "critical", "label": gettext_noop("Critical"), "short": "C"},
    {"value": 3, "key": "high", "label": gettext_noop("High"), "short": "H"},
    {"value": 2, "key": "medium", "label": gettext_noop("Medium"), "short": "M"},
    {"value": 1, "key": "low", "label": gettext_noop("Low"), "short": "L"},
]
SEVERITY_BY_VALUE = {s["value"]: s for s in SEVERITIES}
DETAILED_SEVERITIES = {3, 4}
SECTION_KEYS = ["summary", "domains", "findings", "observations", "action_plan"]
CLOSED_FINDING_STATUSES = {"dismissed", "mitigated", "resolved", "closed", "deprecated"}
ACTION_PLAN_EXCLUDED = {"active", "deprecated"}


def _date(value):
    return value.isoformat() if value else None


def _actors(manager):
    return [str(actor) for actor in manager.all()]


def _ratio(counts):
    assessable = counts["compliant"] + counts["partially_compliant"] + counts["non_compliant"]
    if not assessable:
        return None
    return round((counts["compliant"] + 0.5 * counts["partially_compliant"]) * 100 / assessable, 1)


def _counts(rows):
    counts = {key: 0 for key in [*RESULT_KEYS, "not_assessed"]}
    for ra in rows:
        counts[ra.result if ra.result in counts else "not_assessed"] += 1
    counts["assessed"] = sum(counts[key] for key in RESULT_KEYS)
    counts["ratio"] = _ratio(counts)
    return counts


def _finding_tone(status_key):
    if status_key == "in_progress":
        return "progress"
    if status_key in {"mitigated", "resolved", "closed"}:
        return "done"
    if status_key in {"dismissed", "deprecated"}:
        return "muted"
    return "open"


def _control_item(control):
    return {
        "id": str(control.id),
        "name": control.name,
        "status": control.status or "--",
        "status_label": control.get_status_display() if control.status else _("Undefined"),
        "owners": _actors(control.owner),
        "eta": _date(control.eta),
        "href": f"/applied-controls/{control.id}",
    }


def _findings(assessment, user, ra_by_requirement, section_of):
    assessment_controls = AppliedControl.objects.filter(
        requirement_assessments__compliance_assessment=assessment
    )
    bound_here = Q(requirement_assessment__compliance_assessment=assessment) | Q(
        findings_assessment__compliance_assessment=assessment
    )
    unbound = Q(
        requirement_assessment__isnull=True,
        findings_assessment__compliance_assessment__isnull=True,
    ) & (
        Q(applied_controls__in=assessment_controls)
        | Q(requirement_node_id__in=list(ra_by_requirement), folder=assessment.folder)
    )
    findings = (
        Finding.objects.filter(id__in=_accessible_ids(user, Finding))
        .filter(bound_here | unbound)
        .distinct()
        .select_related("requirement_assessment", "findings_assessment")
        .prefetch_related(
            "evidences",
            Prefetch(
                "applied_controls",
                queryset=AppliedControl.objects.prefetch_related(
                    "owner",
                    "evidences",
                    Prefetch(
                        "requirement_assessments",
                        queryset=RequirementAssessment.objects.filter(
                            compliance_assessment=assessment
                        ).only("id", "requirement_id"),
                    ),
                ),
            ),
        )
    )

    items = []
    for finding in findings:
        requirement_ids = []
        raised_on = finding.requirement_assessment
        if raised_on and raised_on.requirement_id in ra_by_requirement and raised_on.compliance_assessment_id == assessment.id:
            requirement_ids.append(raised_on.requirement_id)
        if finding.requirement_node_id in ra_by_requirement and finding.requirement_node_id not in requirement_ids:
            requirement_ids.append(finding.requirement_node_id)
        controls = list(finding.applied_controls.all())
        for control in controls:
            for ra in control.requirement_assessments.all():
                if ra.requirement_id not in requirement_ids:
                    requirement_ids.append(ra.requirement_id)
        requirement_ids.sort(key=lambda rid: ra_by_requirement[rid]["order"])

        evidence_names = []
        for evidence in [*finding.evidences.all(), *(e for c in controls for e in c.evidences.all())]:
            if evidence.name not in evidence_names:
                evidence_names.append(evidence.name)

        severity = SEVERITY_BY_VALUE.get(finding.severity)
        items.append(
            {
                "id": str(finding.id),
                "ref_id": finding.ref_id or "",
                "name": finding.name,
                "description": finding.description or "",
                "severity": finding.severity,
                "severity_key": severity["key"] if severity else "info",
                "severity_label": _(severity["label"] if severity else finding.get_severity_display().capitalize()),
                "status": finding.status,
                "status_label": finding.get_status_display(),
                "status_tone": _finding_tone(finding.status),
                "open": finding.status not in CLOSED_FINDING_STATUSES,
                "requirement_ids": requirement_ids,
                "requirements": [ra_by_requirement[rid]["obs"] for rid in requirement_ids],
                "sections": sorted({section_of[rid] for rid in requirement_ids if rid in section_of}),
                "controls": [_control_item(c) for c in controls],
                "evidence": evidence_names,
                "href": f"/findings/{finding.id}",
                "follow_up_id": str(finding.findings_assessment_id),
                "follow_up": finding.findings_assessment.name,
            }
        )

    items.sort(key=lambda f: (-f["severity"], f["ref_id"] or "~", f["name"].lower()))
    for item in items:
        item["code"] = item["ref_id"] or "—"
        item["label"] = item["ref_id"] or item["name"]
    return items


def _follow_ups(assessment, user, findings, ra_by_requirement):
    """Group the report's findings under their follow-up, so none is listed twice.

    Follow-ups tied to this audit but still empty (a converted gap) are added too,
    since they appear nowhere else in the report.
    """
    ra_ids = [entry["ra"].id for entry in ra_by_requirement.values()]
    control_ids = list(
        AppliedControl.objects.filter(requirement_assessments__in=ra_ids).values_list("id", flat=True)
    )
    evidence_ids = list(
        Evidence.objects.filter(
            Q(requirement_assessments__in=ra_ids) | Q(applied_controls__in=control_ids)
        ).values_list("id", flat=True)
    )
    linked_here = (
        Q(compliance_assessment=assessment)
        | Q(source="requirement", source_object_id__in=ra_ids)
        | Q(source="control", source_object_id__in=control_ids)
        | Q(source="evidence", source_object_id__in=evidence_ids)
    )
    follow_ups = (
        FindingsAssessment.objects.filter(id__in=_accessible_ids(user, FindingsAssessment))
        .filter(linked_here | Q(id__in={f["follow_up_id"] for f in findings}))
        .distinct()
        .prefetch_related("authors")
    )

    by_follow_up = {}
    for finding in findings:
        by_follow_up.setdefault(finding["follow_up_id"], []).append(finding)

    groups = []
    for follow_up in follow_ups:
        items = by_follow_up.get(str(follow_up.id), [])
        groups.append(
            {
                "id": str(follow_up.id),
                "ref_id": follow_up.ref_id or "",
                "name": follow_up.name,
                # The binder "Raise a finding" creates holds this audit's own findings.
                "is_binder": follow_up.compliance_assessment_id == assessment.id and not follow_up.source,
                "status": follow_up.status or "",
                "status_label": follow_up.get_status_display() if follow_up.status else "",
                "owners": _actors(follow_up.authors),
                "due_date": _date(follow_up.due_date),
                "href": f"/findings-assessments/{follow_up.id}",
                "findings": items,
                "open_count": sum(1 for f in items if f["open"]),
            }
        )
    groups.sort(key=lambda g: (not g["is_binder"], not g["findings"], g["ref_id"] or "~", g["name"].lower()))
    return groups


def build_audit_report(user, assessment_id: str | None = None) -> dict | None:
    from core.views import _compliance_assessment_pdf_context

    choices = _assessment_choices(_accessible_ids(user, ComplianceAssessment))
    if assessment_id:
        if not any(choice["id"] == assessment_id for choice in choices):
            return None
    elif choices:
        assessment_id = choices[0]["id"]
    else:
        return {"assessments": [], "assessment": None}

    assessment = ComplianceAssessment.objects.select_related(
        "framework", "folder", "perimeter"
    ).get(id=assessment_id)
    rows = list(assessment.get_requirement_assessments(include_non_assessable=False))
    context = _compliance_assessment_pdf_context(assessment, rows)

    ra_by_requirement = {}
    for order, ra in enumerate(context["requirement_assessments"]):
        result = ra.result or "not_assessed"
        ref = ra.requirement.ref_id or ra.requirement.name or ""
        abbr = RESULT_ABBR.get(result, "—")
        observation = (ra.observation or "").strip()
        ra_by_requirement[ra.requirement_id] = {
            "order": order,
            "ra": ra,
            "obs": {
                "ref_id": ref,
                "result": result,
                "abbr": abbr,
                "observation": observation,
                "href": f"/requirement-assessments/{ra.id}",
            },
        }

    section_of = {}
    domains = []
    for index, section in enumerate(context["sections"]):
        section_rows = [row for group in section["groups"] for row in group["rows"]]
        for row in section_rows:
            section_of[row.requirement_id] = index
        node = section["node"]
        domains.append(
            {
                "index": index,
                "ref_id": node.ref_id if node else "",
                "name": (node.name if node else "") or _("Requirements"),
                **_counts(section_rows),
                "findings": [],
            }
        )

    findings = _findings(assessment, user, ra_by_requirement, section_of)
    for finding in findings:
        for index in finding["sections"]:
            domains[index]["findings"].append(finding["label"])

    totals = _counts(context["requirement_assessments"])
    rated = [d for d in domains if d["ratio"] is not None]
    strongest = max(rated, key=lambda d: d["ratio"]) if rated else None
    weakest = min(rated, key=lambda d: d["ratio"]) if len(rated) > 1 else None

    finding_requirements = {rid for f in findings for rid in f["requirement_ids"]}
    observations = [
        entry["obs"]
        for rid, entry in ra_by_requirement.items()
        if entry["obs"]["result"] == "partially_compliant" and rid not in finding_requirements
    ]

    plan = {}
    for finding in findings:
        for control in finding["controls"]:
            if control["status"] in ACTION_PLAN_EXCLUDED:
                continue
            entry = plan.setdefault(control["id"], {**control, "findings": []})
            entry["findings"].append(finding["label"])
    action_plan = sorted(plan.values(), key=lambda c: (c["eta"] is None, c["eta"] or "", c["name"].lower()))

    severity_counts = [
        {**s, "label": _(s["label"]), "count": sum(1 for f in findings if f["severity"] == s["value"])}
        for s in SEVERITIES
    ]
    framework = assessment.framework
    return {
        "assessments": choices,
        "assessment": {
            "id": str(assessment.id),
            "name": assessment.name,
            "ref_id": assessment.ref_id or "",
            "version": assessment.version or "",
            "status": assessment.get_status_display() if assessment.status else "",
            "status_key": assessment.status or "",
            "framework": framework.name if framework else "",
            "framework_ref": (getattr(framework, "ref_id", "") or "") if framework else "",
            "folder": assessment.folder.name if assessment.folder else "",
            "perimeter": assessment.perimeter.name if assessment.perimeter else "",
            "authors": _actors(assessment.authors),
            "reviewers": _actors(assessment.reviewers),
            "href": f"/compliance-assessments/{assessment.id}",
        },
        "generated_on": date_format(timezone.localtime(), "j M Y, H:i"),
        "generated_at": timezone.localtime().isoformat(),
        "summary": {
            **totals,
            "total": len(context["requirement_assessments"]),
            "reviewed_pct": round(totals["assessed"] * 100 / len(rows)) if rows else 0,
            "assessable": totals["compliant"] + totals["partially_compliant"] + totals["non_compliant"],
            "strongest": strongest,
            "weakest": weakest,
        },
        "domains": domains,
        "findings": findings,
        "follow_ups": _follow_ups(assessment, user, findings, ra_by_requirement),
        "severity_counts": severity_counts,
        "detailed_findings": [f for f in findings if f["severity"] in DETAILED_SEVERITIES],
        "observations": observations,
        "action_plan": action_plan,
    }


def audit_workbook(payload: dict) -> bytes:
    workbook = Workbook()
    assessment = payload["assessment"]
    summary = payload["summary"]
    sections = payload.get("sections") or SECTION_KEYS
    sheet = workbook.active
    sheet.sheet_view.rightToLeft = get_language_bidi()
    sheet.title = _("Summary") if "summary" in sections else _("Assessment")
    severity_text = " / ".join(f"{s['label']} {s['count']}" for s in payload["severity_counts"])
    for row in [
        [_("Assessment"), assessment["name"]],
        [_("Framework"), assessment["framework"]],
        [_("Domain"), assessment["folder"]],
        [_("Perimeter"), assessment["perimeter"]],
        [_("Status"), assessment["status"]],
        [_("Authors"), ", ".join(assessment["authors"])],
        [_("Reviewers"), ", ".join(assessment["reviewers"])],
        [_("Generated on"), payload["generated_on"]],
    ]:
        sheet.append(row)

    for row in [] if "summary" not in sections else [
        [],
        [_("Compliance ratio"), f"{summary['ratio']}%" if summary["ratio"] is not None else "-"],
        [_("Formula"), _("(I + 0.5 x PI) / (I + PI + NI), N/A excluded")],
        [_("Controls assessed"), summary["assessed"]],
        [_("Implemented (I)"), summary["compliant"]],
        [_("Partially implemented (PI)"), summary["partially_compliant"]],
        [_("Not implemented (NI)"), summary["non_compliant"]],
        [_("Not applicable (N/A)"), summary["not_applicable"]],
        [_("Not assessed"), summary["not_assessed"]],
        [_("Strongest domain"), f"{summary['strongest']['name']} ({summary['strongest']['ratio']}%)" if summary["strongest"] else "-"],
        [_("Weakest domain"), f"{summary['weakest']['name']} ({summary['weakest']['ratio']}%)" if summary["weakest"] else "-"],
        [_("Findings"), f"{len(payload['findings'])} ({severity_text})"],
        [_("Observations"), len(payload["observations"])],
    ]:
        sheet.append(row)

    def table(key, title, headers, rows):
        if key not in sections:
            return
        target = workbook.create_sheet(title)
        target.sheet_view.rightToLeft = get_language_bidi()
        target.append(headers)
        for row in rows:
            target.append(row)

    table(
        "domains",
        _("Results by domain"),
        [_("Domain"), _("Controls"), "I", "PI", "NI", "N/A", _("Not assessed"), _("Ratio %"), _("Findings")],
        [
            [f"{d['ref_id']} {d['name']}".strip(), d["assessed"], d["compliant"], d["partially_compliant"],
             d["non_compliant"], d["not_applicable"], d["not_assessed"],
             d["ratio"] if d["ratio"] is not None else "", ", ".join(d["findings"])]
            for d in payload["domains"]
        ]
        + [[_("Total"), summary["assessed"], summary["compliant"], summary["partially_compliant"],
            summary["non_compliant"], summary["not_applicable"], summary["not_assessed"],
            summary["ratio"] if summary["ratio"] is not None else "", len(payload["findings"])]],
    )
    table(
        "findings",
        _("Findings"),
        ["ID", _("Title"), _("Follow-up"), _("Severity"), _("Status"), _("Description"), _("Requirement observations"),
         _("Applied controls"), _("Evidence")],
        [
            [f["ref_id"], f["name"], f["follow_up"], f["severity_label"], f["status_label"], f["description"],
             "; ".join(f"{r['ref_id']}: {r['observation'] + ' ' if r['observation'] else ''}({r['abbr']})" for r in f["requirements"]),
             "; ".join(f"{c['name']} [{c['status_label']}]" for c in f["controls"]),
             ", ".join(f["evidence"])]
            for g in payload["follow_ups"]
            for f in g["findings"]
        ],
    )
    table(
        "findings",
        _("Follow-ups"),
        ["ID", _("Follow-up"), _("Status"), _("Owner"), _("Due date"), _("Findings"), _("Open")],
        [
            [g["ref_id"], g["name"] + (f" ({_('Raised in this audit')})" if g["is_binder"] else ""), g["status_label"],
             ", ".join(g["owners"]), g["due_date"] or "", len(g["findings"]), g["open_count"]]
            for g in payload["follow_ups"]
        ],
    )
    table(
        "observations",
        _("Observations"),
        ["ID", _("Observation")],
        [[o["ref_id"], o["observation"]] for o in payload["observations"]],
    )
    table(
        "action_plan",
        _("Action plan"),
        [_("Applied control"), _("Linked findings"), _("Owner"), _("ETA"), _("Status")],
        [[c["name"], ", ".join(c["findings"]), ", ".join(c["owners"]), c["eta"] or "", c["status_label"]]
         for c in payload["action_plan"]],
    )

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


SEVERITY_COLORS = {
    "critical": "B91C1C",
    "high": "C2410C",
    "medium": "B45309",
    "low": "1D4ED8",
    "info": "475569",
}


def audit_document(payload: dict) -> bytes:
    from docx.shared import Pt

    from core.report_docx import BLUE, NAVY, ReportDocument, color

    assessment = payload["assessment"]
    summary = payload["summary"]
    sections = payload.get("sections") or SECTION_KEYS
    numbers = payload.get("section_numbers") or {}
    findings = payload["findings"]
    doc = ReportDocument(f"{assessment['name']} · {_('Audit report')}")

    def severity(finding):
        return finding["severity_label"], color(SEVERITY_COLORS.get(finding["severity_key"]))

    prefix = f"{assessment['framework_ref']} — " if assessment["framework_ref"] else ""
    doc.title(
        _("Audit report"),
        f"{prefix}{assessment['name']}",
        f"{assessment['framework']} · {_('Generated on')} {payload['generated_on']}",
    )
    perimeter = assessment["folder"] + (f" — {assessment['perimeter']}" if assessment["perimeter"] else "")
    doc.key_values(
        [
            (_("Perimeter"), perimeter),
            (
                _("Assessment status"),
                f"{assessment['status'] or '—'} · {summary['reviewed_pct']}% {_('reviewed')}",
            ),
            (_("Authors"), ", ".join(assessment["authors"])),
            (_("Reviewers"), ", ".join(assessment["reviewers"])),
        ]
    )

    if "summary" in sections:
        doc.heading(
            numbers.get("summary"),
            _("Summary"),
            _("Computed from requirement answers: ratio = (I + 0.5×PI) / assessable, N/A excluded."),
        )
        ratio = (
            f"{summary['ratio']}% = ({summary['compliant']} + 0.5×{summary['partially_compliant']}) / {summary['assessable']}"
            if summary["ratio"] is not None
            else _("No implemented, partial or non-implemented answers yet")
        )
        assessed = f"{summary['assessed']} ({summary['not_applicable']} {_('not applicable')})"
        if summary["not_assessed"]:
            assessed += f" · {summary['not_assessed']} {_('of')} {summary['total']} {_('not assessed yet')}"

        def domain_label(domain):
            return f"{domain['ref_id']} {domain['name']} — {domain['ratio']}%".strip() if domain else "—"

        counts = " / ".join(f"{s['label']} {s['count']}" for s in payload["severity_counts"])
        doc.key_values(
            [
                (_("Compliance ratio"), ratio),
                (_("Controls assessed"), assessed),
                (_("Strongest domain"), domain_label(summary["strongest"])),
                (_("Weakest domain"), domain_label(summary["weakest"])),
                (_("Findings"), f"{len(findings)} — {counts}"),
                (_("Observations"), str(len(payload["observations"]))),
            ]
        )

    if "domains" in sections:
        doc.heading(
            numbers.get("domains"),
            _("Results by domain"),
            _("Requirement answers grouped by top-level framework node. Same ratio formula per group."),
        )

        def ratio_text(value):
            return f"{value}%" if value is not None else "—"

        rows = [
            [f"{d['ref_id']} {d['name']}".strip(), d["assessed"], d["compliant"], d["partially_compliant"],
             d["non_compliant"], d["not_applicable"], ratio_text(d["ratio"]), ", ".join(d["findings"]) or "—"]
            for d in payload["domains"]
        ]
        rows.append(
            [(_("Total"), NAVY), summary["assessed"], summary["compliant"], summary["partially_compliant"],
             summary["non_compliant"], summary["not_applicable"], ratio_text(summary["ratio"]), len(findings)]
        )
        doc.grid(
            [_("Domain"), _("Controls"), "I", "PI", "NI", "N/A", _("Ratio"), _("Findings")],
            rows,
            [5.6, 1.6, 1.0, 1.0, 1.0, 1.1, 1.5, 4.6],
        )

    if "findings" in sections:
        doc.heading(
            numbers.get("findings"),
            _("Findings"),
            _("Findings recorded in the follow-up module. Owner and ETA come from each finding's linked applied control."),
        )
        for group in payload["follow_ups"]:
            title = group["name"]
            details = [f"{len(group['findings'])} {_('findings')}"]
            if group["is_binder"]:
                details.append(_("Raised in this audit"))
            if group["status_label"]:
                details.append(group["status_label"])
            if group["due_date"]:
                details.append(f"{_('Due date')} {group['due_date']}")
            doc.subheading(f"{group['ref_id']} {title} — {' · '.join(details)}".strip())
            if group["findings"]:
                doc.grid(
                    ["ID", _("Title"), _("Severity"), _("Status")],
                    [[f["code"], f["name"], severity(f), f["status_label"]] for f in group["findings"]],
                    [2.8, 9.6, 2.4, 2.6],
                )
            else:
                doc.paragraph(_("No findings recorded in this follow-up yet."))
        if not payload["follow_ups"]:
            doc.paragraph(_("No findings are linked to this assessment's requirements or applied controls."))

        detailed = payload["detailed_findings"]
        if detailed:
            doc.subheading(_("Details — Critical & High"))
            for finding in detailed:
                head = doc.document.add_paragraph()
                head.paragraph_format.space_before = Pt(8)
                head.paragraph_format.keep_with_next = True
                if finding["ref_id"]:
                    doc.text(head, f"{finding['ref_id']} ", bold=True, color=BLUE)
                doc.text(head, f"{finding['name']}  ", bold=True, color=NAVY)
                label, label_color = severity(finding)
                doc.text(head, label, bold=True, color=label_color, size=8.5)
                doc.key_values(
                    [
                        (_("Follow-up"), finding["follow_up"]),
                        (_("Description"), finding["description"]),
                        (
                            _("Requirement obs."),
                            "; ".join(
                                f"{r['ref_id']}: {r['observation'] + ' ' if r['observation'] else ''}({r['abbr']})"
                                for r in finding["requirements"]
                            ),
                        ),
                        (
                            _("Applied control"),
                            "\n".join(
                                f"{c['name']} [{c['status_label']}] · {_('owner')} {', '.join(c['owners']) or '—'}"
                                + (f" · {_('ETA')} {c['eta']}" if c["eta"] else "")
                                for c in finding["controls"]
                            )
                            or _("None linked"),
                        ),
                        (_("Evidence"), ", ".join(finding["evidence"]) or _("None attached")),
                    ]
                )

    if "observations" in sections:
        doc.heading(
            numbers.get("observations"),
            _("Observations"),
            _(
                "Requirement answers marked Partially implemented with no linked finding; "
                "text is the requirement's observation field, verbatim."
            ),
        )
        if payload["observations"]:
            doc.grid(
                ["ID", _("Observation")],
                [[o["ref_id"], o["observation"] or _("No observation recorded")] for o in payload["observations"]],
                [2.8, 14.6],
            )
        else:
            doc.paragraph(_("No partially implemented requirements without a finding."))

    if "action_plan" in sections:
        doc.heading(
            numbers.get("action_plan"),
            _("Action plan"),
            _("All non-active applied controls linked to this assessment's findings, sorted by ETA."),
        )
        if payload["action_plan"]:
            doc.grid(
                [_("Applied control"), _("Linked findings"), _("Owner"), _("ETA"), _("Status")],
                [[c["name"], ", ".join(c["findings"]), ", ".join(c["owners"]) or "—", c["eta"] or "—", c["status_label"]]
                 for c in payload["action_plan"]],
                [5.8, 3.8, 3.4, 2.2, 2.2],
            )
        else:
            doc.paragraph(_("No pending applied controls are linked to the findings."))

    return doc.to_bytes()


def _selected_sections(raw: str | None) -> list[str]:
    requested = {key.strip() for key in (raw or "").split(",")}
    selected = [key for key in SECTION_KEYS if key in requested]
    return selected or list(SECTION_KEYS)


def report_language(request):
    """Exports follow the language the UI is showing, which can differ from the profile language."""
    requested = request.query_params.get("lang")
    supported = {code for code, _name in settings.LANGUAGES}
    return override(requested if requested in supported else get_language())


def _payload_or_404(request):
    payload = build_audit_report(request.user, request.query_params.get("assessment"))
    if payload is None:
        return None, Response(
            {"error": "Assessment not found or not visible."},
            status=status.HTTP_404_NOT_FOUND,
        )
    sections = _selected_sections(request.query_params.get("sections"))
    payload["sections"] = sections
    payload["section_numbers"] = {key: index for index, key in enumerate(sections, start=1)}
    return payload, None


class AuditReportView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.query_params.get("choices") == "1":
            choices = _assessment_choices(_accessible_ids(request.user, ComplianceAssessment))
            return Response({"assessments": choices})
        payload, error = _payload_or_404(request)
        return error or Response(payload)


class AuditReportXlsxView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        with report_language(request):
            payload, error = _payload_or_404(request)
            if error or payload["assessment"] is None:
                return error or Response(status=status.HTTP_404_NOT_FOUND)
            workbook = audit_workbook(payload)
        response = HttpResponse(
            workbook,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="audit-report.xlsx"'
        return response


class AuditReportDocxView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        with report_language(request):
            payload, error = _payload_or_404(request)
            if error or payload["assessment"] is None:
                return error or Response(status=status.HTTP_404_NOT_FOUND)
            document = audit_document(payload)
        response = HttpResponse(
            document,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = 'attachment; filename="audit-report.docx"'
        return response


class AuditReportPdfView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from core.views import _render_weasyprint_pdf

        with report_language(request):
            payload, error = _payload_or_404(request)
            if error or payload["assessment"] is None:
                return error or Response(status=status.HTTP_404_NOT_FOUND)
            try:
                pdf = _render_weasyprint_pdf(render_to_string("core/audit_report_pdf.html", payload))
            except RuntimeError as exc:
                return Response({"error": str(exc)}, status=status.HTTP_501_NOT_IMPLEMENTED)
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="audit-report.pdf"'
        return response
