import os
from collections import defaultdict
from datetime import date, timedelta
from huey import crontab
from huey.contrib.djhuey import periodic_task, task, db_periodic_task
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    ValidationFlow,
)
from iam.models import User
from django.core.mail import EmailMessage, send_mail
from django.conf import settings
from django.db import models
import logging
from global_settings.models import GlobalSettings

import logging.config
import structlog


from django.core.management import call_command

logging.config.dictConfig(settings.LOGGING)
logger = structlog.getLogger(__name__)


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="0"))
def check_controls_with_expired_eta():
    expired_controls = (
        AppliedControl.objects.exclude(status__in=["active", "deprecated"])
        .filter(eta__lt=date.today(), eta__isnull=False)
        .prefetch_related("owner")
    )
    # Group by individual owner
    owner_controls = defaultdict(list)
    for control in expired_controls:
        for owner in control.owner.all():
            for email in owner.get_emails():
                owner_controls[email].append(control)
    # Send personalized email to each owner
    for owner_email, controls in owner_controls.items():
        send_notification_email_expired_eta(owner_email, controls)


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="10"))
def check_compliance_assessments_due_in_week():
    """Check for ComplianceAssessments due in 7 days"""
    target_date = date.today() + timedelta(days=7)
    assessments_due_soon = (
        ComplianceAssessment.objects.filter(due_date=target_date)
        .exclude(status__in=["done", "deprecated"])
        .prefetch_related("authors")
    )

    # Group by individual author
    author_assessments = defaultdict(list)
    for assessment in assessments_due_soon:
        for author in assessment.authors.all():
            for email in author.get_emails():
                author_assessments[email].append(assessment)

    # Send personalized email to each author
    for author_email, assessments in author_assessments.items():
        send_compliance_assessment_due_soon_notification(
            author_email, assessments, days=7
        )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="15"))
def check_compliance_assessments_due_tomorrow():
    """Check for ComplianceAssessments due in 1 day"""
    target_date = date.today() + timedelta(days=1)
    assessments_due_tomorrow = (
        ComplianceAssessment.objects.filter(due_date=target_date)
        .exclude(status__in=["done", "deprecated"])
        .prefetch_related("authors")
    )

    # Group by individual author
    author_assessments = defaultdict(list)
    for assessment in assessments_due_tomorrow:
        for author in assessment.authors.all():
            for email in author.get_emails():
                author_assessments[email].append(assessment)

    # Send personalized email to each author
    for author_email, assessments in author_assessments.items():
        send_compliance_assessment_due_soon_notification(
            author_email, assessments, days=1
        )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="20"))
def check_applied_controls_expiring_in_week():
    """Check for AppliedControls due in 7 days"""
    target_date = date.today() + timedelta(days=7)
    controls_due_soon = (
        AppliedControl.objects.filter(expiry_date=target_date)
        .exclude(status__in=["deprecated"])
        .prefetch_related("owner")
    )

    # Group by individual owner
    owner_controls = defaultdict(list)
    for control in controls_due_soon:
        for owner in control.owner.all():
            for email in owner.get_emails():
                owner_controls[email].append(control)

    # Send personalized email to each owner
    for owner_email, controls in owner_controls.items():
        send_applied_control_expiring_soon_notification(owner_email, controls, days=7)


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="25"))
def check_applied_controls_expiring_tomorrow():
    """Check for AppliedControls due in 1 day"""
    target_date = date.today() + timedelta(days=1)
    controls_due_tomorrow = (
        AppliedControl.objects.filter(expiry_date=target_date)
        .exclude(status__in=["deprecated"])
        .prefetch_related("owner")
    )

    # Group by individual owner
    owner_controls = defaultdict(list)
    for control in controls_due_tomorrow:
        for owner in control.owner.all():
            for email in owner.get_emails():
                owner_controls[email].append(control)

    # Send personalized email to each owner
    for owner_email, controls in owner_controls.items():
        send_applied_control_expiring_soon_notification(owner_email, controls, days=1)


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="30"))
def check_evidences_expiring_in_week():
    """Check for Evidences expiring in 7 days"""
    target_date = date.today() + timedelta(days=7)
    evidences_expiring_soon = (
        Evidence.objects.filter(expiry_date=target_date)
        .exclude(status__in=["expired"])
        .prefetch_related("owner")
    )

    # Group by individual owner
    owner_evidences = defaultdict(list)
    for evidence in evidences_expiring_soon:
        for owner in evidence.owner.all():
            for email in owner.get_emails():
                owner_evidences[email].append(evidence)

    # Send personalized email to each owner
    for owner_email, evidences in owner_evidences.items():
        send_evidence_expiring_soon_notification(owner_email, evidences, days=7)


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="35"))
def check_evidences_expiring_tomorrow():
    """Check for Evidences expiring in 1 day"""
    target_date = date.today() + timedelta(days=1)
    evidences_expiring_tomorrow = (
        Evidence.objects.filter(expiry_date=target_date)
        .exclude(status__in=["expired"])
        .prefetch_related("owner")
    )

    # Group by individual owner
    owner_evidences = defaultdict(list)
    for evidence in evidences_expiring_tomorrow:
        for owner in evidence.owner.all():
            for email in owner.get_emails():
                owner_evidences[email].append(evidence)

    # Send personalized email to each owner
    for owner_email, evidences in owner_evidences.items():
        send_evidence_expiring_soon_notification(owner_email, evidences, days=1)


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="40"))
def check_validation_flows_deadline_in_week():
    """Check for ValidationFlows with deadline in 7 days (only submitted status)"""
    target_date = date.today() + timedelta(days=7)
    validations_due_soon = ValidationFlow.objects.filter(
        validation_deadline=target_date, status=ValidationFlow.Status.SUBMITTED
    )

    # Group by individual approver
    approver_validations = {}
    for validation in validations_due_soon:
        if validation.approver and validation.approver.email:
            approver_email = validation.approver.email
            if approver_email not in approver_validations:
                approver_validations[approver_email] = []
            approver_validations[approver_email].append(validation)

    # Send personalized email to each approver
    for approver_email, validations in approver_validations.items():
        send_validation_deadline_notification(approver_email, validations, days=7)


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="45"))
def check_validation_flows_deadline_tomorrow():
    """Check for ValidationFlows with deadline in 1 day (only submitted status)"""
    target_date = date.today() + timedelta(days=1)
    validations_due_tomorrow = ValidationFlow.objects.filter(
        validation_deadline=target_date, status=ValidationFlow.Status.SUBMITTED
    )

    # Group by individual approver
    approver_validations = {}
    for validation in validations_due_tomorrow:
        if validation.approver and validation.approver.email:
            approver_email = validation.approver.email
            if approver_email not in approver_validations:
                approver_validations[approver_email] = []
            approver_validations[approver_email].append(validation)

    # Send personalized email to each approver
    for approver_email, validations in approver_validations.items():
        send_validation_deadline_notification(approver_email, validations, days=1)


# ------ ValidationFlow: deadline today (per-validation, branded HTML) ----------


# Statuses a ValidationFlow can still be acted on (deadline reminder is pointless
# for terminal states). For now only "submitted" actually waits on the approver,
# matching the existing -7d/-1d jobs.
_VALIDATION_OPEN_STATUSES = (ValidationFlow.Status.SUBMITTED,)


def _format_validation_user(user) -> str:
    """Render a User as 'First Last' or fall back to email, mirroring the
    rendering used by `send_validation_flow_created_notification`."""
    if not user:
        return "Unknown"
    name = f"{(user.first_name or '').strip()} {(user.last_name or '').strip()}".strip()
    return name or (user.email or "Unknown")


def _validation_event_status_label(event_type: str) -> str:
    try:
        return ValidationFlow.Status(event_type).label
    except ValueError:
        return event_type.replace("_", " ").title()


def _format_validation_events_history(validation) -> str:
    """Plain-text events timeline for validation outcome emails (newest first)."""
    lines = []
    for event in validation.events.select_related("event_actor").order_by("-created_at"):
        actor = _format_validation_user(event.event_actor)
        timestamp = event.created_at.strftime("%m/%d/%Y, %I:%M:%S %p")
        line = f"- {_validation_event_status_label(event.event_type)} — {actor} — {timestamp}"
        if event.event_notes:
            line += f"\n  {event.event_notes.strip()}"
        lines.append(line)
    return "\n".join(lines)


def _format_validation_events_history_html(validation) -> str:
    """HTML events timeline block for validation outcome emails (newest first)."""
    from html import escape

    items = []
    for event in validation.events.select_related("event_actor").order_by("-created_at"):
        status_label = escape(_validation_event_status_label(event.event_type))
        actor = escape(_format_validation_user(event.event_actor))
        timestamp = escape(event.created_at.strftime("%m/%d/%Y, %I:%M:%S %p"))
        note_html = ""
        if event.event_notes:
            note_html = (
                f'<div style="margin-top:4px;color:#374151;font-size:13px;">'
                f"{escape(event.event_notes.strip())}</div>"
            )
        items.append(
            f'<div style="padding:12px 0;border-bottom:1px solid #e5e7eb;">'
            f'<div style="font-weight:bold;color:#111827;">{status_label}</div>'
            f'<div style="color:#6b7280;font-size:13px;">{actor} · {timestamp}</div>'
            f"{note_html}"
            f"</div>"
        )
    if not items:
        return ""
    return (
        '<div style="margin:16px 0;border:1px solid #e5e7eb;border-radius:8px;'
        'overflow:hidden;background:#fafafa;padding:0 16px;">'
        f"{''.join(items)}"
        "</div>"
    )


def _validation_common_context(validation) -> dict:
    """Base context shared by every validation-flow email (created / deadline /
    outcome). Subject lines and detail tables can pick whichever keys they need.
    """
    return {
        "validation_ref_id": validation.ref_id or "",
        "validation_deadline": validation.validation_deadline.strftime("%Y-%m-%d")
        if validation.validation_deadline
        else "Not set",
        "folder_name": validation.folder.name if validation.folder else "Unknown",
        "request_notes": validation.request_notes or "",
        "validation_url": _assignment_url(f"validation-flows/{validation.id}"),
    }


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="18"))
def check_validation_flows_deadline_today():
    """Notify each approver when one of their validations is due *today*.

    Sends one branded HTML email per (validation, approver) pair so the
    approver sees the full validation details and a CTA, matching the
    style of the "created" and reminder emails. Naturally idempotent
    under a daily cron because the filter is `validation_deadline = today`.
    """
    queryset = ValidationFlow.objects.filter(
        validation_deadline=date.today(),
        status__in=_VALIDATION_OPEN_STATUSES,
    ).select_related("approver", "requester", "folder")

    for validation in queryset:
        if not validation.approver or not validation.approver.email:
            continue
        approver_email = validation.approver.email
        if not check_email_configuration(approver_email, [validation]):
            continue

        context = _validation_common_context(validation)
        context["requester_name"] = _format_validation_user(validation.requester)

        detail_specs = [
            ("ref_id_label", context["validation_ref_id"]),
            ("requester_label", context["requester_name"]),
            ("deadline_label", context["validation_deadline"]),
            ("domain_label", context["folder_name"]),
            ("notes_label", context["request_notes"]),
        ]

        _deliver_assignment_email(
            "validation_deadline_today",
            context,
            detail_specs,
            context["validation_url"],
            approver_email,
        )


# ------ ValidationFlow: outcome -> requester (per-validation, branded HTML) -----


# Map terminal/feedback statuses to the YAML template used for the requester
# notification. Expired is omitted — that transition is system-driven and has
# no requester-facing template yet.
_VALIDATION_OUTCOME_TEMPLATES = {
    ValidationFlow.Status.ACCEPTED: "validation_accepted",
    ValidationFlow.Status.REJECTED: "validation_rejected",
    ValidationFlow.Status.CHANGE_REQUESTED: "validation_change_requested",
    ValidationFlow.Status.DROPPED: "validation_dropped",
    ValidationFlow.Status.REVOKED: "validation_revoked",
}


@task()
def send_validation_outcome_notification(
    validation_flow_id, new_status, decider_user_id=None, event_notes=""
):
    """Notify the requester when an approver settles a validation flow.

    Picks the template by the new status (accepted / rejected /
    change_requested / dropped / revoked). Includes the full events history
    so the requester can review the timeline without opening the app.

    Decider + notes are passed in (rather than re-read from FlowEvent)
    because this is called from the serializer right after the transition
    and we already have both values in hand.
    """
    template_name = _VALIDATION_OUTCOME_TEMPLATES.get(new_status)
    if not template_name:
        logger.debug(
            "No outcome template for validation status %s; skipping email",
            new_status,
        )
        return

    try:
        validation = ValidationFlow.objects.select_related(
            "requester", "folder"
        ).prefetch_related("events__event_actor").get(id=validation_flow_id)
    except ValidationFlow.DoesNotExist:
        logger.error(
            f"ValidationFlow with id {validation_flow_id} not found "
            "for outcome notification"
        )
        return

    if not validation.requester or not validation.requester.email:
        logger.warning(
            f"No requester email for validation flow {validation.ref_id}; "
            "outcome email skipped"
        )
        return

    requester_email = validation.requester.email
    if not check_email_configuration(requester_email, [validation]):
        return

    decider = None
    if decider_user_id:
        decider = User.objects.filter(id=decider_user_id).first()
    approver_name = _format_validation_user(decider or validation.approver)

    context = _validation_common_context(validation)
    context["approver_name"] = approver_name
    context["events_history"] = _format_validation_events_history(validation)
    # Outcome-specific notes override request_notes so the requester sees the
    # decision-time message (approver feedback / rejection reason / change
    # request body) rather than what they originally submitted.
    context["request_notes"] = event_notes or ""

    detail_specs = [
        ("ref_id_label", context["validation_ref_id"]),
        ("approver_label", approver_name),
        ("domain_label", context["folder_name"]),
        ("notes_label", context["request_notes"]),
    ]

    _deliver_assignment_email(
        template_name,
        context,
        detail_specs,
        context["validation_url"],
        requester_email,
        secondary_section_html=_format_validation_events_history_html(validation),
        secondary_heading="Events history",
    )


@task()
def send_notification_email_expired_eta(owner_email, controls):
    if not check_email_configuration(owner_email, controls):
        return

    from .email_utils import render_email_template, format_control_list

    context = {
        "control_count": len(controls),
        "control_list": format_control_list(controls),
    }

    rendered = render_email_template("expired_controls", context)
    if rendered:
        send_notification_email(rendered["subject"], rendered["body"], owner_email)
    else:
        logger.error(
            f"Failed to render expired_controls email template for {owner_email}"
        )


def send_email_now(
    subject: str,
    message: str,
    recipient: str,
    html_message: str | None = None,
    connection=None,
) -> None:
    """Synchronous send through core.mailer; failures propagate to the caller.
    Pass `connection` (from core.mailer.open_connection) to batch several
    sends over one session; the caller owns its lifecycle."""
    from core import mailer

    mailer.send(
        subject, message, recipient, html_body=html_message, connection=connection
    )


@task()
def send_notification_email(subject, message, owner_email, html_message=None):
    try:
        logger.debug(
            "Sending notification email",
            subject=subject,
            message=message,
            recipient=owner_email,
        )
        if html_message:
            # HTML-only avoids Gmail clipping from large multipart/alternative payloads.
            email = EmailMessage(
                subject=subject,
                body=html_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[owner_email],
            )
            email.content_subtype = "html"
            email.send(fail_silently=False)
        else:
            send_mail(
                subject=subject,
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[owner_email],
                fail_silently=False,
            )
        logger.info(
            "Notification email sent successfully",
            recipient=owner_email,
            subject=subject,
        )
    except Exception as e:
        logger.error(
            "Failed to send notification email",
            recipient=owner_email,
            subject=subject,
            error=str(e),
        )


@task()
def check_email_configuration(owner_email, controls):
    notifications_enable_mailing = GlobalSettings.objects.get(name="general").value.get(
        "notifications_enable_mailing", False
    )
    if not notifications_enable_mailing:
        logger.warning(
            "Email notification is disabled. You can enable it under Extra/Settings. Skipping for now."
        )
        return False

    # Check required email settings
    required_settings = ["EMAIL_HOST", "EMAIL_PORT", "DEFAULT_FROM_EMAIL"]
    missing_settings = [
        setting
        for setting in required_settings
        if not hasattr(settings, setting) or not getattr(settings, setting)
    ]

    if missing_settings:
        error_msg = f"Cannot send email notification: Missing email settings: {', '.join(missing_settings)}"
        logger.error(error_msg)
        return False

    if not owner_email:
        logger.error("Cannot send email notification: No recipient email provided")
        return False

    return True


@periodic_task(crontab(hour="22", minute="30"))
def auditlog_retention_cleanup():
    retention_days = getattr(settings, "AUDITLOG_RETENTION_DAYS", 90)
    before_date = date.today() - timedelta(days=retention_days)

    try:
        call_command("auditlogflush", "--before-date", before_date.isoformat(), "--yes")
        logger.info(f"Successfully cleaned up audit logs before {before_date}")
    except Exception as e:
        logger.error(f"Failed to clean up audit logs: {str(e)}")


@periodic_task(crontab(hour="*/3"))
def auditlog_prune():
    try:
        call_command("prune_auditlog")
        logger.debug("Successfully pruned audit logs")
    except Exception as e:
        logger.error(f"Failed to prune the audit logs: {str(e)}")


# ==============================================================================
# Deadline / ETA reminders
#
# Spec (per docs/notifications):
#   - Compliance Assessments       -> authors, at due - 3d / due / due + 3d
#   - Risk / Findings / Entity     -> authors, at due
#   - Applied Controls / Policies  -> owners, on the ETA day, only when status
#                                     is still "to_do" or "in_progress"
#
# All reminders are suppressed when the underlying object is already in a
# terminal status (done / deprecated for assessments; deprecated/active for
# controls — handled per-task because the status vocabularies differ).
#
# Each task scans the matching rows for "today + offset" (exact-day match)
# which makes them naturally idempotent: a daily cron will fire each reminder
# once per object/recipient on the right day and never again.
# ==============================================================================


# Statuses that suppress every assessment-style reminder. Matches Assessment
# (and subclasses RiskAssessment / FindingsAssessment / EntityAssessment) and
# ComplianceAssessment, which share the same vocabulary.
_ASSESSMENT_TERMINAL_STATUSES = ("done", "deprecated")

# Statuses for which an Applied Control / Policy ETA reminder is still useful.
# Excludes "active" (work delivered), "deprecated" (no longer tracked),
# "on_hold" (intentionally paused) and "--" (undefined / placeholder).
_CONTROL_ACTIVE_REMINDER_STATUSES = ("to_do", "in_progress")


def _assessment_reminder_payload(assessment, *, url_prefix: str) -> tuple:
    """Build context, detail rows, and deep link for an assessment reminder.

    Shared by every assessment subtype (Compliance / Risk / Findings / Entity)
    so each reminder email has the same shape, regardless of which periodic
    task triggered it.
    """
    framework = getattr(assessment, "framework", None)
    context = {
        "assessment_id": str(assessment.id),
        "assessment_name": assessment.name,
        "assessment_status": assessment.get_status_display()
        if assessment.status
        else "Not set",
        "assessment_due_date": assessment.due_date.strftime("%Y-%m-%d")
        if assessment.due_date
        else "Not set",
        "framework_name": framework.name if framework else "No framework",
        "folder_name": assessment.folder.name if assessment.folder else "Default",
    }
    detail_specs = [
        ("name_label", context["assessment_name"]),
        ("framework_label", context["framework_name"]) if framework else None,
        ("status_label", context["assessment_status"]),
        ("due_date_label", context["assessment_due_date"]),
        ("domain_label", context["folder_name"]),
    ]
    detail_specs = [spec for spec in detail_specs if spec is not None]
    object_url = _assignment_url(f"{url_prefix}/{assessment.id}")
    return context, detail_specs, object_url


def _send_assessment_reminders(
    queryset, *, template_name: str, url_prefix: str, recipient_field: str = "authors"
) -> None:
    """Send a reminder per (assessment, recipient) pair.

    `recipient_field` resolves to an M2M of Actors on the assessment. We send
    one branded email per recipient so each Actor's clients see the deep link
    rendered as a CTA without merging unrelated objects into a single digest.
    """
    for assessment in queryset:
        recipients = getattr(assessment, recipient_field).all()
        if not recipients:
            continue
        context, detail_specs, object_url = _assessment_reminder_payload(
            assessment, url_prefix=url_prefix
        )
        sent_to = set()
        for actor in recipients:
            for email in actor.get_emails():
                if not email or email in sent_to:
                    continue
                sent_to.add(email)
                _deliver_assignment_email(
                    template_name, context, detail_specs, object_url, email
                )


def _send_control_eta_reminders(
    queryset, *, template_name: str, url_prefix: str, prefix: str
) -> None:
    """Send ETA-day reminders for AppliedControl / Policy rows to their owners.

    `prefix` is the YAML/context key prefix ("control" or "policy") so the
    same code path renders both templates with their natural variable names.
    """
    for control in queryset:
        owners = control.owner.all()
        if not owners:
            continue
        context = {
            f"{prefix}_id": str(control.id),
            f"{prefix}_name": control.name,
            f"{prefix}_description": control.description or "No description provided",
            f"{prefix}_ref_id": control.ref_id or "N/A",
            f"{prefix}_status": control.get_status_display(),
            f"{prefix}_priority": control.get_priority_display()
            if control.priority
            else "Not set",
            f"{prefix}_eta": control.eta.strftime("%Y-%m-%d")
            if control.eta
            else "Not set",
            "folder_name": control.folder.name if control.folder else "Default",
        }
        detail_specs = [
            ("name_label", context[f"{prefix}_name"]),
            ("description_label", control.description or ""),
            ("ref_id_label", control.ref_id or ""),
            ("status_label", context[f"{prefix}_status"]),
            ("priority_label", context[f"{prefix}_priority"]),
            ("eta_label", context[f"{prefix}_eta"]),
            ("domain_label", context["folder_name"]),
        ]
        object_url = _assignment_url(f"{url_prefix}/{control.id}")
        sent_to = set()
        for actor in owners:
            for email in actor.get_emails():
                if not email or email in sent_to:
                    continue
                sent_to.add(email)
                _deliver_assignment_email(
                    template_name, context, detail_specs, object_url, email
                )


# ------ Compliance assessments: due - 3d / due / due + 3d ----------------------


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="5"))
def check_compliance_assessments_due_in_3d():
    """Notify authors when a ComplianceAssessment is due in exactly 3 days."""
    target_date = date.today() + timedelta(days=3)
    queryset = (
        ComplianceAssessment.objects.filter(due_date=target_date)
        .exclude(status__in=_ASSESSMENT_TERMINAL_STATUSES)
        .prefetch_related("authors", "framework", "folder")
    )
    _send_assessment_reminders(
        queryset,
        template_name="compliance_assessment_due_in_3d",
        url_prefix="compliance-assessments",
    )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="8"))
def check_compliance_assessments_due_today():
    """Notify authors when a ComplianceAssessment is due today."""
    queryset = (
        ComplianceAssessment.objects.filter(due_date=date.today())
        .exclude(status__in=_ASSESSMENT_TERMINAL_STATUSES)
        .prefetch_related("authors", "framework", "folder")
    )
    _send_assessment_reminders(
        queryset,
        template_name="compliance_assessment_due_today",
        url_prefix="compliance-assessments",
    )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="11"))
def check_compliance_assessments_delayed_3d():
    """Notify authors when a ComplianceAssessment is 3 days past due."""
    target_date = date.today() - timedelta(days=3)
    queryset = (
        ComplianceAssessment.objects.filter(due_date=target_date)
        .exclude(status__in=_ASSESSMENT_TERMINAL_STATUSES)
        .prefetch_related("authors", "framework", "folder")
    )
    _send_assessment_reminders(
        queryset,
        template_name="compliance_assessment_delayed",
        url_prefix="compliance-assessments",
    )


# ------ Risk / Findings / Entity assessments: due today ------------------------


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="14"))
def check_risk_assessments_due_today():
    """Notify authors when a RiskAssessment is due today."""
    from core.models import RiskAssessment

    queryset = (
        RiskAssessment.objects.filter(due_date=date.today())
        .exclude(status__in=_ASSESSMENT_TERMINAL_STATUSES)
        .prefetch_related("authors", "folder")
    )
    _send_assessment_reminders(
        queryset,
        template_name="risk_assessment_due_today",
        url_prefix="risk-assessments",
    )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="17"))
def check_findings_assessments_due_today():
    """Notify authors when a FindingsAssessment is due today."""
    from core.models import FindingsAssessment

    queryset = (
        FindingsAssessment.objects.filter(due_date=date.today())
        .exclude(status__in=_ASSESSMENT_TERMINAL_STATUSES)
        .prefetch_related("authors", "folder")
    )
    _send_assessment_reminders(
        queryset,
        template_name="findings_assessment_due_today",
        url_prefix="findings-assessments",
    )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="20"))
def check_entity_assessments_due_today():
    """Notify authors when an EntityAssessment is due today."""
    try:
        from tprm.models import EntityAssessment
    except Exception as exc:  # noqa: BLE001 - tprm app may be optional
        logger.warning(f"EntityAssessment reminder skipped, import failed: {exc}")
        return

    queryset = (
        EntityAssessment.objects.filter(due_date=date.today())
        .exclude(status__in=_ASSESSMENT_TERMINAL_STATUSES)
        .prefetch_related("authors", "folder")
    )
    _send_assessment_reminders(
        queryset,
        template_name="entity_assessment_due_today",
        url_prefix="entity-assessments",
    )


# ------ Applied Controls / Policies: ETA day, only to_do / in_progress ----------


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="23"))
def check_applied_controls_eta_today():
    """Notify owners when an Applied Control's ETA is today and it's not yet done.

    Excludes policies, which are AppliedControl rows with category='policy' and
    are handled by `check_policies_eta_today` so they deep-link to /policies/.
    """
    queryset = (
        AppliedControl.objects.filter(
            eta=date.today(), status__in=_CONTROL_ACTIVE_REMINDER_STATUSES
        )
        .exclude(category="policy")
        .prefetch_related("owner", "folder")
    )
    _send_control_eta_reminders(
        queryset,
        template_name="applied_control_eta_reached",
        url_prefix="applied-controls",
        prefix="control",
    )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="6", minute="26"))
def check_policies_eta_today():
    """Notify owners when a Policy's ETA is today and it's not yet done.

    Policies share the AppliedControl table; we filter on category='policy' and
    deep-link to /policies/ so the recipient lands on the right surface.
    """
    queryset = (
        AppliedControl.objects.filter(
            eta=date.today(),
            status__in=_CONTROL_ACTIVE_REMINDER_STATUSES,
            category="policy",
        ).prefetch_related("owner", "folder")
    )
    _send_control_eta_reminders(
        queryset,
        template_name="policy_eta_reached",
        url_prefix="policies",
        prefix="policy",
    )


# Assignment notification functions


def send_muraji_email(to_email: str, subject: str, body: str) -> bool:
    """Send email via Muraji API"""
    import requests

    from core.muraji_urls import MURAJI_MAIL_API_URL

    try:
        payload = {
            "recipient_list": [to_email],
            "subject": subject,
            "body": body
        }

        response = requests.post(MURAJI_MAIL_API_URL, json=payload, timeout=30)
        
        if response.ok:
            logger.info(f"Muraji email sent successfully to {to_email}")
            return True
        else:
            logger.error(f"Muraji API error: {response.status_code} - {response.text}")
            return False
    except Exception as e:
        logger.error(f"Failed to send email via Muraji API: {str(e)}")
        return False


def _deliver_assignment_email(
    template_name: str,
    context: dict,
    detail_specs: list,
    object_url: str,
    recipient_email: str,
    *,
    secondary_section_html: str | None = None,
    secondary_heading: str | None = None,
) -> bool:
    """Render an assignment template into Wathbah-branded HTML and send it.

    Shared helper used by every per-entity assignment notifier so they share
    the same visual layout as the audit-status notifications.

    Args:
        template_name: YAML template name (without extension).
        context: Variables for substitution in the template.
        detail_specs: List of (label_key, value) tuples. `label_key` is the
            YAML key for the label (e.g. "name_label"); `value` is the actual
            value to render. Rows with empty values are skipped.
        object_url: Deep link the CTA button points to.
        recipient_email: Recipient address.

    Returns:
        True if the email was queued/sent, False otherwise.
    """
    from .email_utils import render_assignment_html_email, render_email_template

    rendered = render_email_template(template_name, context)
    if not rendered:
        logger.error(
            f"Failed to render {template_name} email template for {recipient_email}"
        )
        return False

    details = [
        (rendered.get(label_key, label_key.replace("_label", "").replace("_", " ").title()), value)
        for label_key, value in detail_specs
    ]

    html_body = render_assignment_html_email(
        intro=rendered.get("intro", ""),
        action=rendered.get("action", ""),
        details=details,
        object_url=object_url,
        details_heading=rendered.get("details_heading", "Details"),
        secondary_heading=secondary_heading
        or rendered.get("events_history_heading", "Events history"),
        secondary_section_html=secondary_section_html,
        cta_label=rendered.get("cta_label", "Open in Muhkam"),
        greeting=rendered.get("greeting", "Hello,"),
        closing=rendered.get("closing", "Thank you."),
    )

    send_notification_email(
        rendered["subject"],
        rendered["body"],
        recipient_email,
        html_message=html_body,
    )
    return True


def _assignment_url(path: str) -> str:
    """Build a deep link from CISO_ASSISTANT_URL + an app path."""
    base_url = getattr(
        settings, "CISO_ASSISTANT_URL", "http://localhost:5173"
    ).rstrip("/")
    return f"{base_url}/{path.lstrip('/')}"


def send_applied_control_assignment_notification(control_id, assigned_user_emails):
    """Notify newly-assigned AppliedControl owners with a branded email."""
    logger.info(
        f"send_applied_control_assignment_notification called with "
        f"control_id={control_id}, emails={assigned_user_emails}"
    )

    if not assigned_user_emails:
        logger.warning("No emails provided for applied control assignment notification")
        return

    try:
        control = AppliedControl.objects.get(id=control_id)
    except AppliedControl.DoesNotExist:
        logger.error(f"AppliedControl with id {control_id} not found")
        return

    context = {
        "control_id": str(control.id),
        "control_name": control.name,
        "control_description": control.description or "No description provided",
        "control_ref_id": control.ref_id or "N/A",
        "control_status": control.get_status_display(),
        "control_priority": control.get_priority_display()
        if control.priority
        else "Not set",
        "control_eta": control.eta.strftime("%Y-%m-%d") if control.eta else "Not set",
        "folder_name": control.folder.name if control.folder else "Default",
    }

    detail_specs = [
        ("name_label", context["control_name"]),
        ("description_label", control.description or ""),
        ("ref_id_label", control.ref_id or ""),
        ("status_label", context["control_status"]),
        ("priority_label", context["control_priority"]),
        ("eta_label", context["control_eta"]),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"applied-controls/{control.id}")

    for email in assigned_user_emails:
        _deliver_assignment_email(
            "applied_control_assignment", context, detail_specs, object_url, email
        )


def send_evidence_assignment_notification(evidence_id, assigned_user_emails):
    """Notify newly-assigned Evidence owners with a branded email."""
    logger.info(
        f"send_evidence_assignment_notification called with evidence_id={evidence_id}, "
        f"emails={assigned_user_emails}"
    )

    if not assigned_user_emails:
        logger.warning("No emails provided for evidence assignment notification")
        return

    try:
        evidence = Evidence.objects.get(id=evidence_id)
    except Evidence.DoesNotExist:
        logger.error(f"Evidence with id {evidence_id} not found")
        return

    context = {
        "evidence_id": str(evidence.id),
        "evidence_name": evidence.name,
        "evidence_description": evidence.description or "No description provided",
        "evidence_status": evidence.get_status_display(),
        "evidence_expiry_date": evidence.expiry_date.strftime("%Y-%m-%d")
        if evidence.expiry_date
        else "Not set",
        "folder_name": evidence.folder.name if evidence.folder else "Default",
    }

    detail_specs = [
        ("name_label", context["evidence_name"]),
        ("description_label", evidence.description or ""),
        ("status_label", context["evidence_status"]),
        ("expiry_label", context["evidence_expiry_date"]),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"evidences/{evidence.id}")

    for email in assigned_user_emails:
        _deliver_assignment_email(
            "evidence_assignment", context, detail_specs, object_url, email
        )


# ------ Evidence lifecycle outcomes (approved / rejected / expired) -------------


_EVIDENCE_OUTCOME_TEMPLATES = {
    Evidence.Status.APPROVED: "evidence_approved",
    Evidence.Status.REJECTED: "evidence_rejected",
    Evidence.Status.EXPIRED: "evidence_expired",
}


def _collect_actor_emails(actors) -> set:
    """Return a deduplicated set of non-empty emails for a queryset/list of Actors."""
    emails = set()
    for actor in actors:
        for email in actor.get_emails():
            if email:
                emails.add(email)
    return emails


def _evidence_common_context(evidence) -> dict:
    return {
        "evidence_id": str(evidence.id),
        "evidence_name": evidence.name,
        "evidence_description": evidence.description or "No description provided",
        "evidence_status": evidence.get_status_display(),
        "evidence_expiry_date": evidence.expiry_date.strftime("%Y-%m-%d")
        if evidence.expiry_date
        else "Not set",
        "folder_name": evidence.folder.name if evidence.folder else "Default",
    }


def _evidence_outcome_recipient_emails(evidence, new_status: str) -> set:
    """Evidence owners; for approved, also owners of every linked AppliedControl."""
    emails = _collect_actor_emails(evidence.owner.all())
    if new_status == Evidence.Status.APPROVED:
        for control in evidence.applied_controls.prefetch_related("owner").all():
            emails |= _collect_actor_emails(control.owner.all())
    return emails


@task()
def send_evidence_outcome_notification(
    evidence_id, new_status, decider_user_id=None
):
    """Notify evidence owners (and linked control owners on approval) of a
    lifecycle outcome: approved, rejected, or expired.

    Fired from EvidenceWriteSerializer on manual status transitions and from
    mark_expired_evidences when the cron auto-flips status on expiry_date.
    """
    template_name = _EVIDENCE_OUTCOME_TEMPLATES.get(new_status)
    if not template_name:
        logger.debug(
            "No outcome template for evidence status %s; skipping email",
            new_status,
        )
        return

    try:
        evidence = Evidence.objects.select_related("folder").prefetch_related(
            "owner", "applied_controls__owner"
        ).get(id=evidence_id)
    except Evidence.DoesNotExist:
        logger.error(f"Evidence with id {evidence_id} not found for outcome email")
        return

    recipient_emails = _evidence_outcome_recipient_emails(evidence, new_status)
    if not recipient_emails:
        logger.warning(
            f"No recipient emails for evidence outcome {new_status}: "
            f"{evidence.name} (ID: {evidence.id})"
        )
        return

    context = _evidence_common_context(evidence)
    decider_name = None
    if decider_user_id and new_status in (
        Evidence.Status.APPROVED,
        Evidence.Status.REJECTED,
    ):
        decider = User.objects.filter(id=decider_user_id).first()
        decider_name = _format_validation_user(decider)
        context["decider_name"] = decider_name

    detail_specs = [
        ("name_label", context["evidence_name"]),
        ("description_label", evidence.description or ""),
        ("status_label", context["evidence_status"]),
    ]
    if decider_name:
        detail_specs.append(("decider_label", decider_name))
    detail_specs.extend(
        [
            ("expiry_label", context["evidence_expiry_date"]),
            ("domain_label", context["folder_name"]),
        ]
    )

    object_url = _assignment_url(f"evidences/{evidence.id}")

    for email in recipient_emails:
        if not check_email_configuration(email, [evidence]):
            continue
        _deliver_assignment_email(
            template_name, context, detail_specs, object_url, email
        )


# ------ SecurityException lifecycle outcomes (expired) --------------------------


def _security_exception_common_context(exception) -> dict:
    return {
        "exception_id": str(exception.id),
        "exception_name": exception.name,
        "exception_description": exception.description or "No description provided",
        "exception_ref_id": exception.ref_id or "N/A",
        "exception_status": exception.get_status_display(),
        "exception_expiration_date": exception.expiration_date.strftime("%Y-%m-%d")
        if exception.expiration_date
        else "Not set",
        "folder_name": exception.folder.name if exception.folder else "Default",
    }


@task()
def send_security_exception_outcome_notification(exception_id, new_status):
    """Notify exception owners when a SecurityException expires.

    Only `expired` is wired today; the helper is structured so in_review /
    approved outcomes (spec #4) can reuse the same entry point later.
    """
    if new_status != "expired":
        logger.debug(
            "No outcome template for security exception status %s; skipping",
            new_status,
        )
        return

    try:
        from core.models import SecurityException

        exception = SecurityException.objects.select_related("folder").prefetch_related(
            "owners"
        ).get(id=exception_id)
    except Exception as exc:
        logger.error(
            f"SecurityException with id {exception_id} not found: {exc}"
        )
        return

    recipient_emails = _collect_actor_emails(exception.owners.all())
    if not recipient_emails:
        logger.warning(
            f"No owner emails for expired security exception {exception.name} "
            f"(ID: {exception.id})"
        )
        return

    context = _security_exception_common_context(exception)
    detail_specs = [
        ("name_label", context["exception_name"]),
        ("description_label", exception.description or ""),
        ("ref_id_label", context["exception_ref_id"]),
        ("status_label", context["exception_status"]),
        ("expiration_label", context["exception_expiration_date"]),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"security-exceptions/{exception.id}")

    for email in recipient_emails:
        if not check_email_configuration(email, [exception]):
            continue
        _deliver_assignment_email(
            "security_exception_expired",
            context,
            detail_specs,
            object_url,
            email,
        )


def send_policy_assignment_notification(policy_id, assigned_user_emails):
    """Notify newly-assigned Policy owners with a branded email.

    Policies are persisted as AppliedControl rows with category=policy. We use a
    dedicated template so the deep link points at /policies/<id> rather than
    /applied-controls/<id>, matching where the UI actually surfaces them.
    """
    logger.info(
        f"send_policy_assignment_notification called with policy_id={policy_id}, "
        f"emails={assigned_user_emails}"
    )

    if not assigned_user_emails:
        logger.warning("No emails provided for policy assignment notification")
        return

    try:
        policy = AppliedControl.objects.get(id=policy_id)
    except AppliedControl.DoesNotExist:
        logger.error(f"Policy (AppliedControl) with id {policy_id} not found")
        return

    context = {
        "policy_id": str(policy.id),
        "policy_name": policy.name,
        "policy_description": policy.description or "No description provided",
        "policy_ref_id": policy.ref_id or "N/A",
        "policy_status": policy.get_status_display(),
        "policy_priority": policy.get_priority_display()
        if policy.priority
        else "Not set",
        "policy_eta": policy.eta.strftime("%Y-%m-%d") if policy.eta else "Not set",
        "folder_name": policy.folder.name if policy.folder else "Default",
    }

    detail_specs = [
        ("name_label", context["policy_name"]),
        ("description_label", policy.description or ""),
        ("ref_id_label", policy.ref_id or ""),
        ("status_label", context["policy_status"]),
        ("priority_label", context["policy_priority"]),
        ("eta_label", context["policy_eta"]),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"policies/{policy.id}")

    for email in assigned_user_emails:
        _deliver_assignment_email(
            "policy_assignment", context, detail_specs, object_url, email
        )


def _mailing_enabled() -> bool:
    """The Settings -> General email notifications switch (read directly)."""
    try:
        return bool(
            GlobalSettings.objects.get(name="general").value.get(
                "notifications_enable_mailing", False
            )
        )
    except GlobalSettings.DoesNotExist:
        return False


@task()
def send_incident_assignment_notification(incident_id, assigned_user_emails):
    """Notify newly-assigned incident owners with a branded email.

    Runs in the background worker so saving the incident never waits on the
    mail server. Honours the email notifications switch in Settings.
    """
    if not assigned_user_emails:
        return
    if not _mailing_enabled():
        logger.warning(
            "Email notification is disabled. Skipping incident assignment email.",
            incident_id=str(incident_id),
        )
        return

    from core.models import Incident

    try:
        incident = Incident.objects.select_related("folder").get(id=incident_id)
    except Incident.DoesNotExist:
        logger.error(f"Incident with id {incident_id} not found")
        return

    reported_at = (
        incident.reported_at.strftime("%Y-%m-%d %H:%M UTC")
        if incident.reported_at
        else "Not set"
    )
    context = {
        "incident_id": str(incident.id),
        "incident_name": incident.name,
        "incident_ref_id": incident.ref_id or "N/A",
        "incident_severity": incident.get_severity_display(),
        "incident_status": incident.get_status_display(),
        "incident_detection": incident.get_detection_display()
        if incident.detection
        else "Not set",
        "incident_reported_at": reported_at,
        "incident_description": incident.description or "No description provided",
        "folder_name": incident.folder.name if incident.folder else "Default",
    }
    detail_specs = [
        ("name_label", incident.name),
        ("ref_id_label", incident.ref_id or ""),
        ("severity_label", context["incident_severity"]),
        ("status_label", context["incident_status"]),
        ("detection_label", context["incident_detection"]),
        ("reported_at_label", reported_at),
        ("description_label", incident.description or ""),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"incidents/{incident.id}")

    for email in dict.fromkeys(e for e in assigned_user_emails if e):
        _deliver_assignment_email(
            "incident_assignment", context, detail_specs, object_url, email
        )


def _incident_owner_emails(incidents) -> list[str]:
    emails = []
    for incident in incidents:
        for actor in incident.owners.all():
            emails.extend(actor.get_emails())
    return list(dict.fromkeys(e for e in emails if e))


@task()
def send_task_status_change_notification(task_node_id, old_status, new_status):
    """Tell the owners of the incidents a task is linked to that its status changed."""
    if not _mailing_enabled():
        logger.warning(
            "Email notification is disabled. Skipping task status email.",
            task_node_id=str(task_node_id),
        )
        return
    from core.models import TaskNode

    try:
        node = TaskNode.objects.select_related("task_template").get(id=task_node_id)
    except TaskNode.DoesNotExist:
        logger.error(f"TaskNode with id {task_node_id} not found")
        return
    template = node.task_template
    incidents = list(template.incidents.all()) if template else []
    emails = _incident_owner_emails(incidents)
    if not emails:
        return

    labels = dict(TaskNode.TASK_STATUS_CHOICES)
    old_label = labels.get(old_status, old_status or "")
    new_label = labels.get(new_status, new_status or "")
    assigned_to = ", ".join(str(a) for a in template.assigned_to.all()) or "Nobody"
    evidence_names = ", ".join(e.name for e in node.evidences.all())
    incident_names = ", ".join(i.name for i in incidents)
    due_date = node.due_date.strftime("%Y-%m-%d") if node.due_date else "Not set"
    review_hint = (
        "The work is ready for your review: open the incident's Tasks tab to accept it or return it with a comment."
        if new_status == "completed"
        else "Open the incident's Tasks tab to follow its corrective actions."
    )
    context = {
        "task_name": template.name,
        "old_status": old_label,
        "new_status": new_label,
        "incident_names": incident_names,
        "incident_id": str(incidents[0].id),
        "assigned_to": assigned_to,
        "due_date": due_date,
        "observation": node.observation or "None",
        "evidence_names": evidence_names or "None",
        "review_hint": review_hint,
    }
    detail_specs = [
        ("name_label", template.name),
        ("incident_label", incident_names),
        ("status_label", f"{old_label} → {new_label}"),
        ("assigned_to_label", assigned_to),
        ("due_date_label", due_date),
        ("observation_label", node.observation or ""),
        ("evidence_label", evidence_names),
    ]
    object_url = _assignment_url(f"incidents/{incidents[0].id}")
    for email in emails:
        _deliver_assignment_email(
            "task_status_changed", context, detail_specs, object_url, email
        )


@task()
def send_task_review_notification(task_node_id):
    """Tell a task's assignees that the incident owner accepted or returned it."""
    if not _mailing_enabled():
        logger.warning(
            "Email notification is disabled. Skipping task review email.",
            task_node_id=str(task_node_id),
        )
        return
    from core.models import TaskNode

    try:
        node = TaskNode.objects.select_related("task_template", "reviewed_by").get(
            id=task_node_id
        )
    except TaskNode.DoesNotExist:
        logger.error(f"TaskNode with id {task_node_id} not found")
        return
    template = node.task_template
    emails = []
    for actor in template.assigned_to.all():
        emails.extend(actor.get_emails())
    emails = list(dict.fromkeys(e for e in emails if e))
    if not emails:
        return

    accepted = node.review_status == TaskNode.ReviewStatus.ACCEPTED
    reviewer = str(node.reviewed_by) if node.reviewed_by else "The incident owner"
    incident_names = ", ".join(i.name for i in template.incidents.all())
    context = {
        "task_name": template.name,
        "task_template_id": str(template.id),
        "reviewer_name": reviewer,
        "incident_names": incident_names,
        "decision_word": "accepted" if accepted else "returned",
        "decision_sentence": "accepted it." if accepted else "returned it for more work.",
        "comment": node.review_comment or "None",
        "next_step": "No further action is needed."
        if accepted
        else "The task is back in progress: address the comment, then mark it completed again.",
    }
    detail_specs = [
        ("name_label", template.name),
        ("incident_label", incident_names),
        ("decision_label", "Accepted" if accepted else "Returned"),
        ("comment_label", node.review_comment or ""),
        ("reviewer_label", reviewer),
    ]
    object_url = _assignment_url(f"task-templates/{template.id}")
    for email in emails:
        _deliver_assignment_email(
            "task_review_result", context, detail_specs, object_url, email
        )


def send_security_exception_assignment_notification(exception_id, assigned_user_emails):
    """Notify newly-assigned SecurityException owners with a branded email."""
    logger.info(
        f"send_security_exception_assignment_notification called with "
        f"exception_id={exception_id}, emails={assigned_user_emails}"
    )

    if not assigned_user_emails:
        logger.warning("No emails provided for security exception assignment notification")
        return

    try:
        from core.models import SecurityException

        exception = SecurityException.objects.get(id=exception_id)
    except SecurityException.DoesNotExist:
        logger.error(f"SecurityException with id {exception_id} not found")
        return

    context = {
        "exception_id": str(exception.id),
        "exception_name": exception.name,
        "exception_description": exception.description or "No description provided",
        "exception_ref_id": exception.ref_id or "N/A",
        "exception_severity": exception.get_severity_display(),
        "exception_status": exception.get_status_display(),
        "exception_expiration_date": exception.expiration_date.strftime("%Y-%m-%d")
        if exception.expiration_date
        else "Not set",
        "folder_name": exception.folder.name if exception.folder else "Default",
    }

    detail_specs = [
        ("name_label", context["exception_name"]),
        ("description_label", exception.description or ""),
        ("ref_id_label", exception.ref_id or ""),
        ("severity_label", context["exception_severity"]),
        ("status_label", context["exception_status"]),
        ("expiration_label", context["exception_expiration_date"]),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"security-exceptions/{exception.id}")

    for email in assigned_user_emails:
        _deliver_assignment_email(
            "security_exception_assignment", context, detail_specs, object_url, email
        )


def send_risk_scenario_assignment_notification(scenario_id, assigned_user_emails):
    """Notify newly-assigned RiskScenario owners with a branded email."""
    logger.info(
        f"send_risk_scenario_assignment_notification called with "
        f"scenario_id={scenario_id}, emails={assigned_user_emails}"
    )

    if not assigned_user_emails:
        logger.warning("No emails provided for risk scenario assignment notification")
        return

    try:
        from core.models import RiskScenario

        scenario = RiskScenario.objects.select_related(
            "risk_assessment", "risk_assessment__folder"
        ).get(id=scenario_id)
    except RiskScenario.DoesNotExist:
        logger.error(f"RiskScenario with id {scenario_id} not found")
        return

    try:
        treatment_display = scenario.get_treatment_display()
    except Exception:
        treatment_display = getattr(scenario, "treatment", "N/A") or "N/A"

    folder = (
        scenario.risk_assessment.folder
        if scenario.risk_assessment and scenario.risk_assessment.folder
        else None
    )

    context = {
        "scenario_id": str(scenario.id),
        "scenario_name": scenario.name,
        "scenario_description": scenario.description or "No description provided",
        "scenario_ref_id": scenario.ref_id or "N/A",
        "risk_assessment_name": scenario.risk_assessment.name
        if scenario.risk_assessment
        else "N/A",
        "scenario_treatment": treatment_display,
        "folder_name": folder.name if folder else "Default",
    }

    detail_specs = [
        ("name_label", context["scenario_name"]),
        ("description_label", scenario.description or ""),
        ("ref_id_label", scenario.ref_id or ""),
        ("risk_assessment_label", context["risk_assessment_name"]),
        ("treatment_label", context["scenario_treatment"]),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"risk-scenarios/{scenario.id}")

    for email in assigned_user_emails:
        _deliver_assignment_email(
            "risk_scenario_assignment", context, detail_specs, object_url, email
        )


def send_metric_instance_assignment_notification(instance_id, assigned_user_emails):
    """Notify newly-assigned MetricInstance owners with a branded email."""
    logger.info(
        f"send_metric_instance_assignment_notification called with "
        f"instance_id={instance_id}, emails={assigned_user_emails}"
    )

    if not assigned_user_emails:
        logger.warning("No emails provided for metric instance assignment notification")
        return

    try:
        from metrology.models import MetricInstance

        instance = MetricInstance.objects.select_related("folder").get(id=instance_id)
    except Exception as exc:
        logger.error(f"MetricInstance with id {instance_id} not found: {exc}")
        return

    target_value = getattr(instance, "target_value", None)
    frequency = (
        instance.get_collection_frequency_display()
        if instance.collection_frequency
        else "Not set"
    )

    context = {
        "metric_id": str(instance.id),
        "metric_name": instance.name,
        "metric_description": instance.description or "No description provided",
        "metric_ref_id": instance.ref_id or "N/A",
        "metric_status": instance.get_status_display(),
        "metric_target_value": str(target_value) if target_value is not None else "Not set",
        "metric_collection_frequency": frequency,
        "folder_name": instance.folder.name if instance.folder else "Default",
    }

    detail_specs = [
        ("name_label", context["metric_name"]),
        ("description_label", instance.description or ""),
        ("ref_id_label", instance.ref_id or ""),
        ("status_label", context["metric_status"]),
        ("target_value_label", context["metric_target_value"]),
        ("frequency_label", context["metric_collection_frequency"]),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"metric-instances/{instance.id}")

    for email in assigned_user_emails:
        _deliver_assignment_email(
            "metric_instance_assignment", context, detail_specs, object_url, email
        )


@task()
def send_task_template_assignment_notification(task_template_id, emails):
    """Send notification when TaskTemplate is assigned to users."""
    if not emails:
        return

    try:
        from core.models import TaskNode, TaskTemplate

        task_template = TaskTemplate.objects.select_related("folder").get(
            id=task_template_id
        )
    except TaskTemplate.DoesNotExist:
        logger.error(f"TaskTemplate with id {task_template_id} not found")
        return

    task_node = (
        TaskNode.objects.filter(task_template=task_template).order_by("due_date").first()
    )
    observation = (task_node.observation if task_node and task_node.observation else "") or ""

    context = {
        "task_id": str(task_template.id),
        "task_name": task_template.name,
        "task_description": task_template.description or "No description provided",
        "task_ref_id": task_template.ref_id or "N/A",
        "task_date": task_template.task_date.strftime("%Y-%m-%d")
        if task_template.task_date
        else "Not set",
        "is_recurrent": "Yes" if task_template.is_recurrent else "No",
        "task_observation": observation or "Not set",
        "folder_name": task_template.folder.name if task_template.folder else "Default",
    }

    detail_specs = [
        ("name_label", context["task_name"]),
        ("description_label", task_template.description or ""),
        ("ref_id_label", task_template.ref_id or ""),
        ("task_date_label", context["task_date"]),
        ("recurrent_label", context["is_recurrent"]),
        ("observation_label", observation),
        ("domain_label", context["folder_name"]),
    ]
    object_url = _assignment_url(f"task-templates/{task_template.id}")

    for email in emails:
        if email and check_email_configuration(email, [task_template]):
            _deliver_assignment_email(
                "task_template_assignment", context, detail_specs, object_url, email
            )


@task()
def send_compliance_assessment_assignment_notification(
    assessment_id, assigned_user_emails
):
    """Send notification when ComplianceAssessment is assigned to users"""
    if not assigned_user_emails:
        return

    try:
        from core.models import ComplianceAssessment

        assessment = ComplianceAssessment.objects.get(id=assessment_id)
    except ComplianceAssessment.DoesNotExist:
        logger.error(f"ComplianceAssessment with id {assessment_id} not found")
        return

    from .email_utils import render_email_template

    context = {
        "assessment_name": assessment.name,
        "assessment_description": assessment.description or "No description provided",
        "assessment_ref_id": assessment.ref_id or "N/A",
        "framework_name": assessment.framework.name
        if assessment.framework
        else "No framework",
        "assessment_status": assessment.get_status_display(),
        "assessment_version": assessment.version or "1.0",
        "assessment_due_date": assessment.due_date.strftime("%Y-%m-%d")
        if assessment.due_date
        else "Not set",
        "folder_name": assessment.folder.name if assessment.folder else "Default",
    }

    for email in assigned_user_emails:
        if email and check_email_configuration(email, [assessment]):
            rendered = render_email_template(
                "compliance_assessment_assignment", context
            )
            if rendered:
                send_notification_email(rendered["subject"], rendered["body"], email)


@task()
def send_compliance_assessment_status_notification(
    assessment_id, recipient_emails, template_name, old_status="", new_status=""
):
    """Send a notification when a ComplianceAssessment (Audit) changes status.

    Drives the review cycle described in the spec:
      - audit_in_review        -> reviewers ("awaiting your review")
      - audit_review_completed -> authors   ("review completed")
      - audit_rejected         -> authors   ("rejected", back to In Progress)
      - audit_deprecated       -> authors   ("deprecated")

    Deduplicates recipient emails and renders the given template with a deep
    link to the audit detail page.
    """
    if not recipient_emails:
        return

    try:
        from core.models import ComplianceAssessment

        assessment = ComplianceAssessment.objects.get(id=assessment_id)
    except ComplianceAssessment.DoesNotExist:
        logger.error(f"ComplianceAssessment with id {assessment_id} not found")
        return

    from .email_utils import render_audit_status_html_email, render_email_template

    status_labels = dict(ComplianceAssessment.Status.choices)

    def status_label(status: str) -> str:
        if not status:
            return "—"
        return status_labels.get(status, status.replace("_", " ").title())

    base_url = getattr(
        settings, "CISO_ASSISTANT_URL", "http://localhost:5173"
    ).rstrip("/")
    context = {
        "assessment_name": assessment.name,
        "framework_name": assessment.framework.name
        if assessment.framework
        else "No framework",
        "assessment_status": assessment.get_status_display(),
        "old_status": status_label(old_status),
        "new_status": status_label(new_status),
        "folder_name": assessment.folder.name if assessment.folder else "Default",
        "assessment_url": f"{base_url}/compliance-assessments/{assessment.id}",
    }

    # Deduplicate while preserving order
    seen = set()
    unique_emails = [
        e for e in recipient_emails if e and not (e in seen or seen.add(e))
    ]

    for email in unique_emails:
        if not check_email_configuration(email, [assessment]):
            continue
        rendered = render_email_template(template_name, context)
        if rendered:
            html_body = render_audit_status_html_email(
                intro=rendered.get("intro", ""),
                action=rendered.get("action", ""),
                assessment_name=context["assessment_name"],
                framework_name=context["framework_name"],
                folder_name=context["folder_name"],
                old_status=context["old_status"],
                new_status=context["new_status"],
                assessment_url=context["assessment_url"],
                details_heading=rendered.get("details_heading", "Audit details"),
                status_heading=rendered.get("status_heading", "Status change"),
                name_label=rendered.get("name_label", "Name"),
                framework_label=rendered.get("framework_label", "Framework"),
                domain_label=rendered.get("domain_label", "Domain"),
                cta_label=rendered.get("cta_label", "Open audit"),
                greeting=rendered.get("greeting", "Hello,"),
                closing=rendered.get("closing", "Thank you."),
            )
            send_notification_email(
                rendered["subject"],
                rendered["body"],
                email,
                html_message=html_body,
            )
        else:
            logger.error(
                f"Failed to render {template_name} email template for {email}"
            )


@task()
def send_compliance_assessment_due_soon_notification(author_email, assessments, days):
    """Send notification when ComplianceAssessment is due soon"""
    if not check_email_configuration(author_email, assessments):
        return

    from .email_utils import render_email_template, format_assessment_list

    context = {
        "assessment_count": len(assessments),
        "assessment_list": format_assessment_list(assessments),
        "days_remaining": days,
        "days_text": "day" if days == 1 else "days",
    }

    template_name = "compliance_assessment_due_soon"
    rendered = render_email_template(template_name, context)
    if rendered:
        send_notification_email(rendered["subject"], rendered["body"], author_email)
    else:
        logger.error(
            f"Failed to render {template_name} email template for {author_email}"
        )


@task()
def send_applied_control_expiring_soon_notification(owner_email, controls, days):
    """Send notification when AppliedControl is due soon"""
    if not check_email_configuration(owner_email, controls):
        return

    from .email_utils import render_email_template, format_control_list

    context = {
        "control_count": len(controls),
        "control_list": format_control_list(controls),
        "days_remaining": days,
        "days_text": "day" if days == 1 else "days",
    }

    template_name = "applied_control_expiring_soon"
    rendered = render_email_template(template_name, context)
    if rendered:
        send_notification_email(rendered["subject"], rendered["body"], owner_email)
    else:
        logger.error(
            f"Failed to render {template_name} email template for {owner_email}"
        )


@task()
def send_evidence_expiring_soon_notification(owner_email, evidences, days):
    """Send notification when Evidence is expiring soon"""
    if not check_email_configuration(owner_email, evidences):
        return

    from .email_utils import render_email_template, format_evidence_list

    context = {
        "evidence_count": len(evidences),
        "evidence_list": format_evidence_list(evidences),
        "days_remaining": days,
        "days_text": "day" if days == 1 else "days",
    }

    template_name = "evidence_expiring_soon"
    rendered = render_email_template(template_name, context)
    if rendered:
        send_notification_email(rendered["subject"], rendered["body"], owner_email)
    else:
        logger.error(
            f"Failed to render {template_name} email template for {owner_email}"
        )


@task()
def send_validation_flow_created_notification(validation_flow):
    """Send a branded HTML notification to the approver when a validation
    flow is submitted for review.

    Uses the same Wathbah HTML layout as the assignment/audit emails so the
    approver sees a logo header, intro, details table and CTA button rather
    than the previous plain-text body.
    """
    if not validation_flow.approver or not validation_flow.approver.email:
        logger.warning(
            f"No approver email for validation flow {validation_flow.ref_id}"
        )
        return

    approver_email = validation_flow.approver.email
    if not check_email_configuration(approver_email, [validation_flow]):
        return

    requester_name = (
        f"{validation_flow.requester.first_name} {validation_flow.requester.last_name}".strip()
        if validation_flow.requester
        and (
            validation_flow.requester.first_name or validation_flow.requester.last_name
        )
        else validation_flow.requester.email
        if validation_flow.requester
        else "Unknown"
    )

    context = {
        "validation_ref_id": validation_flow.ref_id,
        "requester_name": requester_name,
        "validation_deadline": (
            validation_flow.validation_deadline.strftime("%Y-%m-%d")
            if validation_flow.validation_deadline
            else "Not set"
        ),
        "request_notes": validation_flow.request_notes or "",
        "folder_name": validation_flow.folder.name
        if validation_flow.folder
        else "Unknown",
        "validation_url": _assignment_url(f"validation-flows/{validation_flow.id}"),
    }

    detail_specs = [
        ("ref_id_label", context["validation_ref_id"]),
        ("requester_label", requester_name),
        ("deadline_label", context["validation_deadline"]),
        ("domain_label", context["folder_name"]),
        ("notes_label", context["request_notes"]),
    ]

    delivered = _deliver_assignment_email(
        "validation_flow_created",
        context,
        detail_specs,
        context["validation_url"],
        approver_email,
    )
    if delivered:
        logger.info(
            f"Sent validation flow creation notification to {approver_email} "
            f"for {validation_flow.ref_id}"
        )


@task()
def send_validation_deadline_notification(approver_email, validations, days):
    """Send notification about validation deadlines approaching"""
    if not check_email_configuration(approver_email, validations):
        return

    from .email_utils import render_email_template, format_validation_list

    template_name = f"validation_deadline_d{days}"
    s = "s" if len(validations) > 1 else ""
    are = "are" if len(validations) > 1 else "is"
    their = "their" if len(validations) > 1 else "its"

    context = {
        "days": days,
        "validation_list": format_validation_list(validations),
        "validation_count": len(validations),
        "s": s,
        "are": are,
        "their": their,
    }

    rendered = render_email_template(template_name, context)
    if rendered:
        send_notification_email(rendered["subject"], rendered["body"], approver_email)
    else:
        logger.error(
            f"Failed to render {template_name} email template for {approver_email}"
        )


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="2", minute="30"))
def lock_overdue_compliance_assessments():
    """Lock ComplianceAssessments that have exceeded their due_date and move status to in_review"""
    overdue_assessments = (
        ComplianceAssessment.objects.filter(
            due_date__lt=date.today(), due_date__isnull=False, is_locked=False
        )
        .exclude(status__in=["done", "deprecated"])
        .filter(
            models.Q(campaign__isnull=False)  # Associated with a campaign
            | models.Q(
                entityassessment__isnull=False
            )  # Or associated with an entity assessment
        )
        .distinct()
    )

    count = 0
    for assessment in overdue_assessments:
        assessment.is_locked = True
        assessment.status = "in_review"
        assessment.save()
        count += 1
        logger.info(
            f"Locked overdue compliance assessment: {assessment.name} (ID: {assessment.id})"
        )

    if count > 0:
        logger.info(f"Successfully locked {count} overdue compliance assessments")
    else:
        logger.debug("No overdue compliance assessments found to lock")


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="3", minute="0"))
def deactivate_expired_users():
    """Deactivate users whose expiry_date has passed, except superusers"""
    today = date.today()
    expired_users = User.objects.filter(
        expiry_date__lt=today,
        expiry_date__isnull=False,
        is_active=True,
        is_superuser=False,  # Exclude superusers from auto-deactivation
    )

    count = 0
    for user in expired_users:
        user.is_active = False
        user.save()
        count += 1
        logger.info(
            f"Deactivated expired user: {user.email} (ID: {user.id}), expiry date: {user.expiry_date}"
        )

    if count > 0:
        logger.info(f"Successfully deactivated {count} expired users")
    else:
        logger.debug("No expired users found to deactivate")


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="3", minute="35"))
def mark_expired_evidences():
    """Mark evidences as expired when their expiry_date has passed and notify owners."""
    today = date.today()
    expired_evidences = Evidence.objects.filter(
        expiry_date__lt=today,
        expiry_date__isnull=False,
    ).exclude(status="expired")

    count = 0
    for evidence in expired_evidences:
        evidence.status = "expired"
        evidence.save()
        count += 1
        logger.info(
            f"Marked evidence as expired: {evidence.name} (ID: {evidence.id}), "
            f"expiry date: {evidence.expiry_date}"
        )
        send_evidence_outcome_notification(evidence.id, Evidence.Status.EXPIRED)

    if count > 0:
        logger.info(f"Successfully marked {count} evidences as expired")
    else:
        logger.debug("No expired evidences found to mark")


# @db_periodic_task(crontab(minute="*/1"))  # for testing
@db_periodic_task(crontab(hour="3", minute="40"))
def mark_expired_security_exceptions():
    """Mark security exceptions as expired when expiration_date has passed."""
    today = date.today()
    try:
        from core.models import SecurityException
    except Exception as exc:
        logger.warning(f"SecurityException expiry cron skipped: {exc}")
        return

    expired_exceptions = SecurityException.objects.filter(
        expiration_date__lt=today,
        expiration_date__isnull=False,
    ).exclude(status=SecurityException.Status.EXPIRED)

    count = 0
    for exception in expired_exceptions:
        exception.status = SecurityException.Status.EXPIRED
        exception.save()
        count += 1
        logger.info(
            f"Marked security exception as expired: {exception.name} "
            f"(ID: {exception.id}), expiration date: {exception.expiration_date}"
        )
        send_security_exception_outcome_notification(
            exception.id, SecurityException.Status.EXPIRED
        )

    if count > 0:
        logger.info(f"Successfully marked {count} security exceptions as expired")
    else:
        logger.debug("No expired security exceptions found to mark")


@task()
def run_evidence_auto_analysis(evidence_id: str):
    """
    Run auto AI analysis (entity extraction and audit analysis) on an evidence.
    Triggered when evidence attachment is uploaded.
    """
    import base64
    import requests
    from django.utils import timezone

    from core.muraji_urls import (
        MURAJI_ANALYSIS_API_URL,
        MURAJI_ENTITY_EXTRACTION_API_URL,
    )

    ENTITY_EXTRACTION_API_URL = MURAJI_ENTITY_EXTRACTION_API_URL
    AUDIT_ANALYSIS_API_URL = MURAJI_ANALYSIS_API_URL
    
    try:
        evidence = Evidence.objects.get(id=evidence_id)
        
        # Check if evidence has an attachment (via last_revision)
        if not evidence.last_revision or not evidence.last_revision.attachment:
            logger.info(f"Evidence {evidence_id} has no attachment, skipping auto-analysis")
            return
        
        logger.info(f"Starting auto-analysis for evidence: {evidence.name} (ID: {evidence_id})")
        
        # Read the attachment file
        try:
            evidence.last_revision.attachment.seek(0)  # Reset file pointer
            file_content = evidence.last_revision.attachment.read()
            base64_data = base64.b64encode(file_content).decode('utf-8')
            
            # Get file info
            attachment_name = evidence.filename()
            # Determine MIME type from extension
            import mimetypes
            mime_type, _ = mimetypes.guess_type(attachment_name)
            mime_type = mime_type or 'application/octet-stream'
            
            logger.info(f"File: {attachment_name}, MIME: {mime_type}, Size: {len(file_content)} bytes")
        except Exception as e:
            logger.error(f"Failed to read attachment for evidence {evidence_id}: {e}")
            return
        
        # Prepare file payload
        file_payload = {
            "name": attachment_name,
            "mimeType": mime_type,
            "encoding": "base64",
            "data": base64_data
        }
        
        # 1. Run Entity Extraction
        try:
            logger.info(f"Running entity extraction for evidence {evidence_id}")
            entity_response = requests.post(
                ENTITY_EXTRACTION_API_URL,
                json={"files": [file_payload]},
                headers={"Content-Type": "application/json"},
                timeout=300  # 5 minutes
            )
            
            if entity_response.ok:
                entity_result = entity_response.json()
                evidence.ai_analysis = entity_result
                evidence.ai_analysis_updated_at = timezone.now()
                evidence.save(update_fields=["ai_analysis", "ai_analysis_updated_at"])
                logger.info(f"Entity extraction completed for evidence {evidence_id}")
            else:
                logger.error(f"Entity extraction failed for evidence {evidence_id}: {entity_response.text[:500]}")
        except Exception as e:
            logger.error(f"Entity extraction error for evidence {evidence_id}: {e}")
        
        # 2. Run Audit Analysis via Muraji Gemini File Search (assessment_type=evidence)
        try:
            from core.ai_analysis_helpers import build_evidence_muraji_audit_body

            request_body, gemini_documents, _requirements_context = (
                build_evidence_muraji_audit_body(evidence)
            )
            questions = request_body.get('questions', [])
            typical_evidence = request_body.get('typical_evidence', [])

            if not gemini_documents:
                logger.info(
                    f"Skipping audit analysis for evidence {evidence_id} - "
                    "document not indexed in Gemini File Search yet"
                )
            elif questions or typical_evidence:
                logger.info(
                    f"Running audit analysis for evidence {evidence_id} with "
                    f"{len(questions)} questions and {len(typical_evidence)} typical evidence items"
                )

                audit_response = requests.post(
                    AUDIT_ANALYSIS_API_URL,
                    json=request_body,
                    headers={"Content-Type": "application/json"},
                    timeout=300,
                )

                if audit_response.ok:
                    audit_result = audit_response.json()
                    evidence.audit_analysis = audit_result
                    evidence.audit_analysis_updated_at = timezone.now()
                    evidence.save(update_fields=["audit_analysis", "audit_analysis_updated_at"])
                    logger.info(f"Audit analysis completed for evidence {evidence_id}")
                else:
                    logger.error(
                        f"Audit analysis failed for evidence {evidence_id}: "
                        f"{audit_response.text[:500]}"
                    )
            else:
                logger.info(
                    f"Skipping audit analysis for evidence {evidence_id} - "
                    "no questions or typical evidence linked"
                )

        except Exception as e:
            logger.error(f"Audit analysis error for evidence {evidence_id}: {e}")
        
        logger.info(f"Auto-analysis completed for evidence {evidence_id}")
        
    except Evidence.DoesNotExist:
        logger.error(f"Evidence {evidence_id} not found for auto-analysis")
    except Exception as e:
        logger.error(f"Auto-analysis failed for evidence {evidence_id}: {e}")


# Register Gemini upload tasks so Huey can discover them
try:
    from core.tasks_gemini import upload_evidence_to_gemini  # noqa: F401, E402
except ImportError:
    pass  # google-genai not installed


# ==============================================================================
# Applied Control AI Analysis using Muraji API
# ==============================================================================

from core.muraji_urls import MURAJI_ANALYSIS_API_URL


@task()
def run_applied_control_analysis(applied_control_id: str):
    """
    Run AI analysis for an Applied Control using Muraji API.
    Sends evidence info, requirements, questions, and typical evidence.
    """
    try:
        applied_control = AppliedControl.objects.get(id=applied_control_id)

        logger.info(
            "Starting Applied Control AI analysis",
            applied_control_id=applied_control_id,
            applied_control_name=applied_control.name
        )

        # Gather evidence info + durable File Search Store document references.
        evidence_data = []
        gemini_documents = []
        evidences = applied_control.evidences.all()

        for evidence in evidences:
            ev_info = {
                'name': evidence.name,
                'description': evidence.description or '',
            }

            for revision in evidence.revisions.all():
                try:
                    fs = getattr(revision, 'file_search', None)
                    if fs and fs.has_durable_document():
                        gemini_documents.append({
                            'gemini_document_id': fs.gemini_document_id,
                            'gemini_store_id': fs.gemini_store_id,
                            'evidence_name': evidence.name,
                            # Stable upload identifiers — Muraji filters on
                            # evidence_revision_id (see audit.service.js
                            # _buildMetadataFilter) so retrieval is restricted
                            # to exactly these documents, not the whole store.
                            'evidence_revision_id': str(revision.id),
                            'evidence_id': str(evidence.id),
                        })
                except Exception:
                    pass

            evidence_data.append(ev_info)

        # Gather questions and typical evidence from requirement assessments
        questions = []
        typical_evidence = []
        requirements_context = []

        for req_assessment in applied_control.requirement_assessments.select_related(
            'requirement',
            'requirement__framework'
        ).all():
            requirement = req_assessment.requirement

            requirements_context.append({
                'ref_id': requirement.ref_id,
                'name': requirement.name,
                'description': requirement.description or '',
                'framework': requirement.framework.name if requirement.framework else '',
                'provider': requirement.framework.provider if requirement.framework else ''
            })

            if requirement.questions:
                for q_key, q_data in requirement.questions.items():
                    if isinstance(q_data, dict) and 'text' in q_data:
                        questions.append(q_data['text'])

            if requirement.typical_evidence:
                typical_evidence.extend(requirement.typical_evidence)

        # Prepare request body for Muraji API
        request_body = {
            'applied_control': {
                'id': str(applied_control.id),
                'ref_id': applied_control.ref_id,
                'name': applied_control.name,
                'description': applied_control.description or '',
                'status': applied_control.status,
                'category': applied_control.category,
                'csf_function': applied_control.csf_function
            },
            'evidences': evidence_data,
            'gemini_file_search': {
                'document_ids': [d['gemini_document_id'] for d in gemini_documents],
                'evidences': gemini_documents,
            } if gemini_documents else None,
            'requirements': requirements_context,
            'questions': list(set(questions)),
            'typical_evidence': list(set(typical_evidence)),
            'analysis_config': {
                'include_entity_extraction': True,
                'include_compliance_check': True,
                'include_gap_analysis': True,
                'include_recommendations': True
            }
        }

        logger.info(
            "Sending analysis request to Muraji API",
            applied_control_id=applied_control_id,
            muraji_url=MURAJI_ANALYSIS_API_URL,
            evidence_count=len(evidence_data),
            gemini_document_count=len(gemini_documents),
            question_count=len(questions),
            requirement_count=len(requirements_context)
        )

        import requests as http_requests
        response = http_requests.post(
            MURAJI_ANALYSIS_API_URL,
            json=request_body,
            headers={'Content-Type': 'application/json'},
            timeout=300
        )

        if not response.ok:
            logger.error(
                "Muraji API request failed",
                applied_control_id=applied_control_id,
                status_code=response.status_code,
                response_text=response.text
            )
            return

        result = response.json()

        logger.info(
            "Applied Control AI analysis completed",
            applied_control_id=applied_control_id,
            result_keys=list(result.keys()) if isinstance(result, dict) else None
        )

        # Store result in Django cache (shared file-based cache)
        from django.core.cache import cache
        from django.utils import timezone
        cache_key = f"ai_analysis_{applied_control.id}"
        cache.set(cache_key, {
            'result': result,
            'updated_at': timezone.now().isoformat(),
        }, timeout=86400 * 30)  # Cache for 30 days

        return result

    except AppliedControl.DoesNotExist:
        logger.error(
            "Applied Control not found",
            applied_control_id=applied_control_id
        )
    except Exception as e:
        logger.error(
            "Failed to run Applied Control AI analysis",
            applied_control_id=applied_control_id,
            error=str(e)
        )
        raise
