import re

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from auditlog.registry import auditlog

from core.base_models import AbstractBaseModel
from core.models import FilteringLabelMixin, I18nObjectMixin
from core.validators import validate_file_name, validate_file_size
from iam.models import FolderMixin, Folder, User


class DocumentContainer(AbstractBaseModel, FolderMixin, FilteringLabelMixin):
    """Language-independent identity of a managed document.

    Groups its per-locale ``ManagedDocument`` realizations and owns the
    language-independent facts (type, folder, name) plus the typed object
    links (Stream E.1). Links are purely associative — they never drive the
    document's folder or publication state.
    """

    class DocumentType(models.TextChoices):
        POLICY = "policy", _("Policy")
        PROCEDURE = "procedure", _("Procedure")
        CHARTER = "charter", _("Charter")
        RECORD = "record", _("Record")
        MEETING_MINUTES = "meeting_minutes", _("Meeting minutes")
        OTHER = "other", _("Other")

    document_type = models.CharField(
        max_length=20,
        choices=DocumentType.choices,
        default=DocumentType.POLICY,
        verbose_name=_("Document type"),
    )
    ref_id = models.CharField(
        max_length=100, blank=True, default="", verbose_name=_("Reference ID")
    )
    name = models.CharField(max_length=200, blank=True, verbose_name=_("Name"))
    description = models.TextField(blank=True, verbose_name=_("Description"))
    classification = models.ForeignKey(
        "core.ClassificationLevel",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Classification"),
    )

    # Typed object links (Stream E.1). Policy is a proxy of AppliedControl, so the
    # two M2Ms must use distinct reverse names or Django's E304 check fails (the
    # proxy inherits the base's reverse accessor). The frontend labels both "Documents".
    policies = models.ManyToManyField(
        "core.Policy", blank=True, related_name="documents"
    )
    applied_controls = models.ManyToManyField(
        "core.AppliedControl", blank=True, related_name="control_documents"
    )
    task_templates = models.ManyToManyField(
        "core.TaskTemplate", blank=True, related_name="documents"
    )
    processings = models.ManyToManyField(
        "privacy.Processing", blank=True, related_name="documents"
    )
    assets = models.ManyToManyField("core.Asset", blank=True, related_name="documents")
    # The evidence record this document became when it was sent for review
    # (linked to its controls and requirements). Kept so a new version updates
    # that record instead of adding another.
    evidence = models.OneToOneField(
        "core.Evidence",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_document",
        verbose_name=_("Evidence"),
    )
    # When set, only these actors may approve or request changes on a revision, and
    # they are the ones asked when one is submitted for review.
    reviewers = models.ManyToManyField(
        "core.Actor",
        blank=True,
        related_name="reviewed_document_containers",
        verbose_name=_("Reviewers"),
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Document container")
        verbose_name_plural = _("Document containers")
        # Read access limited to the revision in force: no drafts, history or diffs.
        permissions = [
            (
                "view_published_documentcontainer",
                "Can view published document containers",
            )
        ]

    def save(self, *args, **kwargs):
        propagate = False
        if self.pk:
            old = (
                DocumentContainer.objects.filter(pk=self.pk).values("folder_id").first()
            )
            if old and (old["folder_id"] != self.folder_id):
                propagate = True
        super().save(*args, **kwargs)
        # Children denormalize folder from the container, so a
        # container move/publish must reach the already-saved rows too.
        if propagate:
            fields = {"folder_id": self.folder_id}
            self.documents.update(**fields)
            DocumentRevision.objects.filter(document__container=self).update(**fields)
            DocumentAttachment.objects.filter(document__container=self).update(**fields)
            DocumentEdit.objects.filter(revision__document__container=self).update(
                **fields
            )

    def __str__(self):
        return self.name or str(self.id)

    def may_review(self, user) -> bool:
        """With no reviewers set, review is open to anyone the permissions allow."""
        if not self.reviewers.exists():
            return True
        from core.models import Actor

        return self.reviewers.filter(
            id__in=[a.id for a in Actor.get_all_for_user(user)]
        ).exists()


class ManagedDocument(AbstractBaseModel, FolderMixin, I18nObjectMixin):
    """A single-locale realization of a DocumentContainer, owning the versioned
    content (its DocumentRevision chain) and per-locale lifecycle."""

    container = models.ForeignKey(
        DocumentContainer,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="documents",
    )
    name = models.CharField(max_length=200, blank=True, verbose_name=_("Name"))
    description = models.TextField(blank=True, verbose_name=_("Description"))
    current_revision = models.ForeignKey(
        "DocumentRevision",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    template_used = models.CharField(max_length=200, null=True, blank=True)

    fields_to_check = ["container", "locale"]

    class Meta:
        verbose_name = _("Managed document")
        verbose_name_plural = _("Managed documents")

    folder_from = "container"

    def save(self, *args, **kwargs):
        if self.container_id:
            self.folder = self.container.folder

        super().save(*args, **kwargs)

    @property
    def display_name(self):
        if self.name:
            return self.name
        if self.container_id and self.container.name:
            return self.container.name
        return str(self.id)

    def __str__(self):
        return self.display_name


class DocumentRevision(AbstractBaseModel, FolderMixin):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        IN_REVIEW = "in_review", _("In review")
        CHANGE_REQUESTED = "change_requested", _("Change requested")
        VALIDATED = "validated", _("Validated")
        PUBLISHED = "published", _("Published")
        DEPRECATED = "deprecated", _("Deprecated")

    # `reviewer` is also written by mark_change_requested(), so it only means
    # "approver" once the revision reached one of these.
    APPROVED_STATUSES = frozenset(
        {Status.VALIDATED, Status.PUBLISHED, Status.DEPRECATED}
    )

    ACTIVE_STATUSES = frozenset(
        {Status.DRAFT, Status.CHANGE_REQUESTED, Status.IN_REVIEW, Status.VALIDATED}
    )

    document = models.ForeignKey(
        ManagedDocument, on_delete=models.CASCADE, related_name="revisions"
    )
    version_number = models.PositiveIntegerField(default=1)
    content = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.DRAFT
    )
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authored_doc_revisions",
    )
    reviewer = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_doc_revisions",
    )
    reviewer_comments = models.TextField(null=True, blank=True)
    change_summary = models.CharField(max_length=500, blank=True)
    pdf_snapshot = models.FileField(
        null=True,
        blank=True,
        validators=[validate_file_size, validate_file_name],
    )

    class Source(models.TextChoices):
        AUTHORED = "authored", _("Authored")
        UPLOADED = "uploaded", _("Uploaded")
        LINK = "link", _("Linked")

    source = models.CharField(
        max_length=20, choices=Source.choices, default=Source.AUTHORED
    )
    # Source-of-truth file for uploaded revisions (authored revisions render
    # markdown from `content` instead).
    file = models.FileField(
        null=True,
        blank=True,
        validators=[validate_file_size, validate_file_name],
    )
    # Source-of-truth URL for linked revisions (the document lives externally).
    url = models.URLField(blank=True, max_length=2048)
    published_at = models.DateTimeField(null=True, blank=True)
    editing_user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    editing_since = models.DateTimeField(null=True, blank=True)

    fields_to_check = ["document", "version_number"]

    class Meta:
        ordering = ["-version_number"]
        verbose_name = _("Document revision")
        verbose_name_plural = _("Document revisions")

    @classmethod
    def from_db(cls, db, field_names, values, **kwargs):
        instance = super().from_db(db, field_names, values, **kwargs)
        if "content" in field_names:
            instance._loaded_content = instance.content
        return instance

    folder_from = "document"

    def save(self, *args, **kwargs):
        self.folder = self.document.folder

        if self.source == self.Source.UPLOADED and not self.file:
            raise ValidationError("Uploaded revisions require a file.")
        if self.status == self.Status.DRAFT:
            existing = self.document.revisions.filter(status=self.Status.DRAFT).exclude(
                pk=self.pk
            )
            if existing.exists():
                raise ValidationError("Only one draft revision allowed per document.")
        content_changed = getattr(self, "_loaded_content", None) != self.content
        super().save(*args, **kwargs)
        self._loaded_content = self.content
        # References are derived from content only — skip the recompute (and its
        # per-document scan) on status-only transitions and other no-content saves.
        if content_changed and self.document.container_id:
            recompute_references(self.document.container)

    def validate(self, reviewer=None):
        """Validate this revision: mark as approved, pending publication."""
        self.status = self.Status.VALIDATED
        if reviewer:
            self.reviewer = reviewer
        self.save()

    def publish(self):
        """Publish this revision: set PUBLISHED, deprecate old, set as current."""
        with transaction.atomic():
            self.status = self.Status.PUBLISHED
            self.published_at = timezone.now()
            self.save()

            # Deprecate previous published revisions
            self.document.revisions.filter(status=self.Status.PUBLISHED).exclude(
                pk=self.pk
            ).update(status=self.Status.DEPRECATED)

            # Set as current revision
            self.document.current_revision = self
            self.document.save()

    def mark_change_requested(self, reviewer=None, comments=""):
        """Mark this revision as needing changes."""
        self.status = self.Status.CHANGE_REQUESTED
        if reviewer:
            self.reviewer = reviewer
        self.reviewer_comments = comments
        self.save()

    def delete(self, *args, **kwargs):
        container = (
            self.document.container
            if self.document_id and self.document.container_id
            else None
        )
        super().delete(*args, **kwargs)
        # Only drop the blobs once the row deletion is durable.
        if self.pdf_snapshot:
            self.pdf_snapshot.delete(save=False)
        if self.file:
            self.file.delete(save=False)
        if container:
            recompute_references(container)

    def __str__(self):
        return f"{self.document.display_name} v{self.version_number}"


class DocumentAttachment(AbstractBaseModel, FolderMixin):
    """Image or file attached to a managed document, for embedding in markdown."""

    document = models.ForeignKey(
        ManagedDocument,
        on_delete=models.CASCADE,
        related_name="attachments",
    )
    file = models.FileField(
        validators=[validate_file_size, validate_file_name],
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="document_attachments",
    )

    fields_to_check = []

    class Meta:
        verbose_name = _("Document attachment")
        verbose_name_plural = _("Document attachments")

    folder_from = "document"

    def save(self, *args, **kwargs):
        self.folder = self.document.folder
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.file:
            self.file.delete(save=False)
        super().delete(*args, **kwargs)

    def __str__(self):
        return f"Attachment for {self.document.display_name}"


class DocumentEdit(AbstractBaseModel, FolderMixin):
    """Tracks each save of a draft revision for edit history."""

    revision = models.ForeignKey(
        DocumentRevision,
        on_delete=models.CASCADE,
        related_name="edits",
    )
    editor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="document_edits",
    )
    summary = models.CharField(max_length=500, blank=True)
    content_snapshot = models.TextField(blank=True)

    fields_to_check = []

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Document edit")
        verbose_name_plural = _("Document edits")

    folder_from = "revision"

    def save(self, *args, **kwargs):
        self.folder = self.revision.folder
        super().save(*args, **kwargs)

    def __str__(self):
        editor_str = self.editor.email if self.editor else "unknown"
        return f"Edit by {editor_str} on {self.created_at}"


MAX_EDITS_PER_REVISION = 20


def record_document_edit(revision, editor, previous_content):
    """Snapshot a draft's content change, keeping the most recent entries. One
    place, so the editor's PATCH and a workflow leave the same history."""
    if (
        revision.status != DocumentRevision.Status.DRAFT
        or revision.content == previous_content
    ):
        return
    DocumentEdit.objects.create(
        revision=revision,
        editor=editor,
        summary=revision.change_summary or "",
        content_snapshot=revision.content,
    )
    keep = revision.edits.order_by("-created_at").values_list("pk", flat=True)[
        :MAX_EDITS_PER_REVISION
    ]
    revision.edits.exclude(pk__in=list(keep)).delete()


class DocumentTemplate(AbstractBaseModel, FolderMixin, I18nObjectMixin):
    """A reusable content skeleton for seeding a document's markdown.

    Built-ins are synced from ``backend/library/policy_templates/`` by the
    ``sync_document_templates`` management command; customers can add their own.
    Locale variants of one logical template share a ``ref_id``.
    """

    document_type = models.CharField(
        max_length=20,
        choices=DocumentContainer.DocumentType.choices,
        default=DocumentContainer.DocumentType.POLICY,
        verbose_name=_("Document type"),
    )
    ref_id = models.CharField(max_length=100, verbose_name=_("Reference"))
    name = models.CharField(max_length=200, verbose_name=_("Name"))
    description = models.TextField(blank=True, verbose_name=_("Description"))
    provider = models.CharField(
        max_length=200, blank=True, default="", verbose_name=_("Provider")
    )
    content = models.TextField(blank=True)
    builtin = models.BooleanField(default=False)
    # The requirements whose evidence follows this template. Its headings are the
    # 4th source of the "What this document should cover" prompt.
    requirements = models.ManyToManyField(
        "core.RequirementNode",
        blank=True,
        related_name="document_templates",
        verbose_name=_("Requirements"),
    )
    fields_to_check = ["ref_id", "locale"]

    class Meta:
        verbose_name = _("Document template")
        verbose_name_plural = _("Document templates")
        constraints = [
            models.UniqueConstraint(
                fields=["ref_id", "locale"], name="unique_template_ref_locale"
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.locale})"


# --- Document-to-document references (computed from content hyperlinks) --------

# Canonical internal link scheme authored in markdown: [Label](document:<uuid>)
DOCUMENT_LINK_RE = re.compile(
    r"document:([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)


def parse_document_links(content: str) -> set[str]:
    """Extract referenced container ids from markdown content."""
    return set(DOCUMENT_LINK_RE.findall(content or ""))


class DocumentReference(AbstractBaseModel):
    """A directed edge between two DocumentContainers, derived from the content's
    `document:<id>` hyperlinks. System-maintained (never user-edited)."""

    source_container = models.ForeignKey(
        "DocumentContainer",
        on_delete=models.CASCADE,
        related_name="outgoing_references",
    )
    target_container = models.ForeignKey(
        "DocumentContainer",
        on_delete=models.CASCADE,
        related_name="incoming_references",
    )
    fields_to_check = []

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_container", "target_container"],
                name="unique_document_reference",
            )
        ]
        verbose_name = _("Document reference")
        verbose_name_plural = _("Document references")

    def __str__(self):
        return f"{self.source_container_id} -> {self.target_container_id}"


def validate_list(value):
    if not isinstance(value, list):
        raise ValidationError(_("Must be a list."))


def validate_locale_lists(value):
    """``{"en": [...], "ar": [...]}``: each value a list."""
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, list) for k, v in value.items()
    ):
        raise ValidationError(_("Give an object of lists keyed by language."))


class RequirementCoverageChecklist(AbstractBaseModel):
    """The AI-written "What this document should cover" items of one
    requirement, kept so the model is asked once per requirement and language.

    `items` maps a language to a list of ``{"text", "source"}``."""

    requirement = models.OneToOneField(
        "core.RequirementNode",
        on_delete=models.CASCADE,
        related_name="coverage_checklist",
        verbose_name=_("Requirement"),
    )
    items = models.JSONField(
        default=dict, blank=True, validators=[validate_locale_lists], verbose_name=_("Items")
    )
    fields_to_check = []

    class Meta:
        verbose_name = _("Requirement coverage checklist")
        verbose_name_plural = _("Requirement coverage checklists")

    def save(self, *args, **kwargs):
        validate_locale_lists(self.items)
        super().save(*args, **kwargs)

    def items_for(self, locale: str) -> list:
        return list(self.items.get(locale) or [])

    def __str__(self):
        return str(self.requirement)


class DocumentDraftContext(AbstractBaseModel):
    """What a drafted document was made for: its drafting config and the requirements,
    controls and audits it was started from."""

    container = models.OneToOneField(
        DocumentContainer, on_delete=models.CASCADE, related_name="draft_context"
    )
    # The key of the drafting config (doc_management/blueprints/<key>.yaml).
    blueprint_key = models.CharField(max_length=50, blank=True, default="")
    requirement_assessments = models.ManyToManyField(
        "core.RequirementAssessment", blank=True, related_name="drafted_documents"
    )
    applied_controls = models.ManyToManyField(
        "core.AppliedControl", blank=True, related_name="drafted_documents"
    )
    compliance_assessments = models.ManyToManyField(
        "core.ComplianceAssessment", blank=True, related_name="drafted_documents"
    )
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    fields_to_check = []

    class Meta:
        verbose_name = _("Document draft context")
        verbose_name_plural = _("Document draft contexts")

    def __str__(self):
        return f"{self.container} ({self.blueprint_key or '-'})"


class CoverageItem(AbstractBaseModel):
    """One line of "What this document should cover", kept with the document so
    it is written once and its ticks survive."""

    class Source(models.TextChoices):
        DESCRIPTION = "description", _("Description")
        TYPICAL_EVIDENCE = "typical_evidence", _("Typical evidence")
        QUESTION = "question", _("Question")
        TEMPLATE = "template", _("Template")

    class Status(models.TextChoices):
        OPEN = "open", _("Open")
        COVERED = "covered", _("Covered")
        WAIVED = "waived", _("Waived")

    class GeneratedBy(models.TextChoices):
        AI = "ai", _("AI")
        RULES = "rules", _("Rules")

    container = models.ForeignKey(
        DocumentContainer, on_delete=models.CASCADE, related_name="coverage_items"
    )
    requirement = models.ForeignKey(
        "core.RequirementNode",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    requirement_assessment = models.ForeignKey(
        "core.RequirementAssessment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    text = models.CharField(max_length=300)
    source = models.CharField(
        max_length=20, choices=Source.choices, default=Source.DESCRIPTION
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    covered_by_section = models.CharField(max_length=300, blank=True)
    generated_by = models.CharField(
        max_length=10, choices=GeneratedBy.choices, default=GeneratedBy.RULES
    )
    order = models.PositiveIntegerField(default=0)
    fields_to_check = []

    class Meta:
        ordering = ["order"]
        verbose_name = _("Coverage item")
        verbose_name_plural = _("Coverage items")

    def __str__(self):
        return self.text


class DraftWorkspace(AbstractBaseModel):
    """A document being drafted, from the first visit to the drafting page.
    Its id travels in the page's URL, so a reload finds the same library and
    sessions. Private to its author until the document is saved, when it is
    attached to the document."""

    folder = models.ForeignKey(Folder, on_delete=models.CASCADE, related_name="+")
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    container = models.OneToOneField(
        DocumentContainer,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="workspace",
    )
    # Set once the author's library was saved: from then on it replaces the
    # page's starting library (so removed items stay removed).
    library_saved = models.BooleanField(default=False)
    # The drafting page as the author left it, so a reload reopens it: the
    # draft in each language, the brief, the settings and the step.
    state = models.JSONField(default=dict, blank=True)
    fields_to_check = []

    class Meta:
        verbose_name = _("Draft workspace")
        verbose_name_plural = _("Draft workspaces")

    def __str__(self):
        return str(self.id)


class DocumentReview(AbstractBaseModel):
    """One "Review as" pass: the AI read the draft as one reader and left
    comments, each open until the author closes it."""

    workspace = models.ForeignKey(
        DraftWorkspace, on_delete=models.CASCADE, related_name="reviews"
    )
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    role = models.CharField(max_length=40)
    locale = models.CharField(max_length=10, blank=True)
    summary = models.TextField(blank=True)
    # [{"id", "section", "quote", "text", "severity", "status": "open" | "closed"}]
    comments = models.JSONField(default=list, blank=True)
    fields_to_check = []

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Document review")
        verbose_name_plural = _("Document reviews")

    def __str__(self):
        return f"{self.role} review"


class DocumentSource(AbstractBaseModel):
    """One item of a document's library: what the drafting AI may write from.
    It belongs to the document, so every assistant session sees the same
    library. Platform records (evidence, documents, risk scenarios, the risk
    matrix) are pointed at and read fresh; uploads and notes keep their text."""

    class Kind(models.TextChoices):
        EVIDENCE = "evidence", _("Evidence")
        DOCUMENT = "document", _("Document")
        RISK_SCENARIOS = "risk-scenarios", _("Risk scenarios")
        RISK_MATRIX = "risk-matrix", _("Risk matrix")
        APPLIED_CONTROL = "applied-control", _("Applied control")
        POLICY = "policy", _("Policy")
        FRAMEWORK = "framework", _("Framework")
        REQUIREMENT = "requirement", _("Requirement")
        FINDING = "finding", _("Finding")
        ASSET = "asset", _("Asset")
        THIRD_PARTY = "third-party", _("Third party")
        GUIDANCE = "guidance", _("Guidance")
        UPLOAD = "upload", _("Upload")
        NOTE = "note", _("Note")
        RISK_ASSESSMENT = "risk-assessment", _("Risk assessment")
        SECURITY_EXCEPTION = "security-exception", _("Security exception")
        AI_ANALYSIS = "ai-analysis", _("AI analysis result")

    class Status(models.TextChoices):
        INDEXING = "indexing", _("Indexing")
        READY = "ready", _("Ready")
        FAILED = "failed", _("Failed")

    # The drafting workspace holds the library before the document exists;
    # saving the document sets `container` too.
    workspace = models.ForeignKey(
        DraftWorkspace,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="sources",
    )
    container = models.ForeignKey(
        DocumentContainer,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="sources",
    )
    # The page's key for the item, so a reload matches it to the record it
    # came from (e.g. "evidence:<id>", "upload:<name>:<size>:<time>").
    key = models.CharField(max_length=300, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    # What citations use ("Source: <name>"), so it stays as the author saw it.
    name = models.CharField(max_length=300)
    # The platform record, for kinds that point at one (evidence, document,
    # risk matrix); empty for uploads, notes and guidance.
    object_id = models.UUIDField(null=True, blank=True)
    # Indexed text of an upload ("[page N]" markers) or the text of a note.
    text = models.TextField(blank=True)
    pages = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.READY)
    always_on = models.BooleanField(default=False)
    # An upload's file indexed in Gemini File Search (retrieval while drafting).
    file = models.ForeignKey(
        "LibraryFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    order = models.PositiveIntegerField(default=0)
    added_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    fields_to_check = []

    class Meta:
        ordering = ["order"]
        verbose_name = _("Document source")
        verbose_name_plural = _("Document sources")
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "kind", "object_id"],
                condition=models.Q(object_id__isnull=False, workspace__isnull=False),
                name="unique_document_source_record",
            )
        ]

    def __str__(self):
        return self.name


class AssistantSession(AbstractBaseModel):
    """A conversation with the drafting assistant. It starts before the
    document exists (container empty, private to its author) and is attached
    to the document when it is saved; from then on whoever can see the
    document can read it. "New session" archives the current one."""

    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        ARCHIVED = "archived", _("Archived")

    container = models.ForeignKey(
        DocumentContainer,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="assistant_sessions",
    )
    workspace = models.ForeignKey(
        DraftWorkspace,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="assistant_sessions",
    )
    folder = models.ForeignKey(Folder, on_delete=models.CASCADE, related_name="+")
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assistant_sessions",
    )
    title = models.CharField(max_length=200, blank=True)
    locale = models.CharField(max_length=10, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    # The outline this session proposed and the author edited ("Plan it"):
    # [{"title", "purpose", "origin", "ref_ids", "sources"}], in order.
    outline = models.JSONField(default=list, blank=True)
    # The library items this session may build on (their keys); null for the
    # whole library, as it is when the session starts.
    scope = models.JSONField(null=True, blank=True)
    # What an earlier session established, carried over when this one started.
    summary = models.TextField(blank=True)
    fields_to_check = []

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = _("Assistant session")
        verbose_name_plural = _("Assistant sessions")
        constraints = [
            models.UniqueConstraint(
                fields=["container", "created_by"],
                condition=models.Q(status="active", container__isnull=False),
                name="one_active_assistant_session_per_author",
            )
        ]

    def __str__(self):
        return self.title or str(self.id)


class AssistantMessage(AbstractBaseModel):
    """One message of a session. `content` is what the model gets back as
    history; `steps` (a task's checklist) is only shown."""

    class Role(models.TextChoices):
        USER = "user", _("User")
        ASSISTANT = "assistant", _("Assistant")

    class Kind(models.TextChoices):
        CHAT = "chat", _("Chat")
        TASK = "task", _("Task")
        EDIT = "edit", _("Edit")
        ERROR = "error", _("Error")

    session = models.ForeignKey(
        AssistantSession, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=10, choices=Role.choices)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CHAT)
    content = models.TextField(blank=True)
    # [{"text": str, "state": "running" | "done" | "failed"}]
    steps = models.JSONField(default=list, blank=True)
    # The draft an applied edit replaced, which Undo restores. Kept here
    # because before the first save there is no edit history to point at.
    previous_draft = models.TextField(blank=True)
    undone = models.BooleanField(default=False)
    # The library items a reply or edit is based on (names).
    sources = models.JSONField(default=list, blank=True)
    fields_to_check = []

    class Meta:
        ordering = ["created_at"]
        verbose_name = _("Assistant message")
        verbose_name_plural = _("Assistant messages")

    def __str__(self):
        return f"{self.role}: {self.content[:50]}"


def recompute_references(container) -> None:
    """Rebuild `container`'s outgoing references from the current content of its
    per-locale documents. Drops self-links and dangling ids. Idempotent."""
    target_ids: set[str] = set()
    for doc in container.documents.all():
        rev = doc.revisions.first()  # latest by version_number (Meta ordering)
        if rev and rev.content:
            target_ids |= parse_document_links(rev.content)
    target_ids.discard(str(container.id))
    valid = set(
        str(i)
        for i in DocumentContainer.objects.filter(id__in=target_ids).values_list(
            "id", flat=True
        )
    )
    with transaction.atomic():
        DocumentReference.objects.filter(source_container=container).exclude(
            target_container_id__in=valid
        ).delete()
        existing = set(
            str(t)
            for t in DocumentReference.objects.filter(
                source_container=container
            ).values_list("target_container_id", flat=True)
        )
        DocumentReference.objects.bulk_create(
            [
                DocumentReference(source_container=container, target_container_id=t)
                for t in (valid - existing)
            ],
            ignore_conflicts=True,
        )


common_exclude = ["created_at", "updated_at"]

# Registered so document work leaves an audit trail — and, through it, fires the
# engine's internal-event triggers, which derive their model list from this
# registry.
auditlog.register(
    DocumentContainer,
    m2m_fields={"policies", "applied_controls", "task_templates", "assets"},
    exclude_fields=common_exclude,
)
auditlog.register(ManagedDocument, exclude_fields=common_exclude)
auditlog.register(RequirementCoverageChecklist, exclude_fields=common_exclude)
auditlog.register(
    DocumentDraftContext,
    m2m_fields={"requirement_assessments", "applied_controls", "compliance_assessments"},
    exclude_fields=common_exclude,
)
auditlog.register(CoverageItem, exclude_fields=common_exclude)
auditlog.register(
    DocumentRevision,
    # `content` is excluded, so a content-only save writes no log row: DocumentEdit
    # already snapshots every save of a draft, and mirroring whole markdown diffs
    # here would make these the largest rows in the log by far. The editing lock
    # goes too: the editor renews it every few minutes, and each renewal would
    # otherwise be a log row and a `documentrevision.updated` event evaluated
    # against every enabled trigger. What remains — the revision appearing, and
    # its status moving through review to published — is the lifecycle a reader
    # (or a trigger) is after.
    exclude_fields=common_exclude
    + ["content", "file", "pdf_snapshot", "editing_user", "editing_since"],
)



class LibraryFile(AbstractBaseModel):
    """A file uploaded to a draft's library, indexed in the Gemini File Search
    store the way an evidence revision is (``core.FileSearchTable``), so the
    drafting assistant retrieves its relevant passages instead of reading the
    start of its text.

    One row per uploader and file content: uploading the same file again finds
    the same index. Library rows point here (``DocumentSource.file``).
    """

    class UploadStatus(models.TextChoices):
        PENDING = "pending", _("Pending")
        UPLOADING = "uploading", _("Uploading")
        INDEXED = "indexed", _("Indexed")
        FAILED = "failed", _("Failed")

    file_hash = models.CharField(max_length=64)
    file_name = models.CharField(max_length=300)
    uploaded_by = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="+"
    )
    folder = models.ForeignKey(
        Folder, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # Where the upload waits for the background task; emptied once indexed.
    stored_path = models.CharField(max_length=500, blank=True)
    upload_status = models.CharField(
        max_length=10, choices=UploadStatus.choices, default=UploadStatus.PENDING
    )
    gemini_document_id = models.CharField(max_length=500, blank=True)
    # A large PDF is uploaded in page-range chunks: every chunk's document.
    gemini_document_ids = models.JSONField(default=list, blank=True)
    gemini_store_id = models.CharField(max_length=500, blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    error_message = models.CharField(max_length=500, blank=True)
    fields_to_check = []

    class Meta:
        verbose_name = _("Library file")
        verbose_name_plural = _("Library files")
        indexes = [models.Index(fields=["uploaded_by", "file_hash"])]

    def __str__(self):
        return self.file_name

    def is_indexed(self) -> bool:
        return self.upload_status == self.UploadStatus.INDEXED and bool(
            self.gemini_document_id
        )

    def all_document_ids(self) -> list[str]:
        ids = [d for d in (self.gemini_document_ids or []) if d]
        if self.gemini_document_id and self.gemini_document_id not in ids:
            ids.insert(0, self.gemini_document_id)
        return ids
