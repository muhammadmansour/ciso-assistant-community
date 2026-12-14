import difflib
import html
import mimetypes
import re
from uuid import UUID

import requests
import structlog
from django.contrib.auth.models import Permission
from django.db import models, transaction
from django.forms import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import (
    FileUploadParser,
    FormParser,
    JSONParser,
    MultiPartParser,
)
from rest_framework.response import Response
try:
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher, URLFetcherResponse

    WEASYPRINT_AVAILABLE = True
except OSError:
    WEASYPRINT_AVAILABLE = False
    HTML = None
    URLFetcher = None
    URLFetcherResponse = None

import django_filters as df

from core.net_safety import BlockedRequestError, assert_public_url
from core.typst_render import render_mermaid_svg
from core.utils import get_report_timezone
from core.validators import validate_file_name, validate_file_size
from core.views import BaseModelViewSet, GenericFilterSet
from iam.models import RoleAssignment, Folder

from .access import (
    DocumentRBACPermissions,
    PublishedReadMixin,
    full_view_ids,
    has_full_view,
    readable_ids,
)
from .models import (
    DocumentAttachment,
    DocumentContainer,
    DocumentEdit,
    DocumentRevision,
    DocumentTemplate,
    ManagedDocument,
    record_document_edit,
)


class DocumentTemplateViewSet(BaseModelViewSet):
    """CRUD for reusable document content templates (built-in + custom)."""

    model = DocumentTemplate
    filterset_fields = [
        "document_type",
        "folder",
        "locale",
        "builtin",
        "ref_id",
        "provider",
    ]
    serializers_module = "doc_management.serializers"

    @action(detail=False, name="Get locale choices")
    def locale(self, request):
        locales = DocumentTemplate.objects.values_list("locale", flat=True).distinct()
        return Response({loc: loc for loc in sorted(set(filter(None, locales)))})

    @action(detail=False, methods=["post"], url_path="import")
    def import_templates(self, request):
        """Bulk-import custom templates from a .zip of ``<locale>/<name>.md``
        files (same layout as the built-in library)."""
        import zipfile

        from .template_import import import_templates_from_zip

        uploaded = request.FILES.get("file")
        if not uploaded:
            return Response(
                {"error": "No file provided"}, status=status.HTTP_400_BAD_REQUEST
            )
        if not uploaded.name.lower().endswith(".zip"):
            return Response(
                {"file": "invalidFileType"}, status=status.HTTP_400_BAD_REQUEST
            )

        folder_id = request.data.get("folder")
        folder = Folder.objects.filter(id=folder_id).first() if folder_id else None
        if folder is None:
            folder = Folder.get_root_folder()

        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documenttemplate"),
            folder=folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        try:
            result = import_templates_from_zip(uploaded, folder)
        except zipfile.BadZipFile:
            return Response({"file": "invalidZip"}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)


from .serializers import DocumentContainerReadSerializer

logger = structlog.get_logger(__name__)


def _review_reserved():
    # Message key, translated by the document editor.
    return Response(
        {"error": "documentReviewReservedToReviewers"},
        status=status.HTTP_403_FORBIDDEN,
    )


def _queue_review_notification(request, revision):
    """After commit: a submit asks the container's reviewers, a decision (validated,
    change requested, published) tells the revision's author."""
    try:
        from core.tasks import (
            send_document_review_requested_notification,
            send_document_revision_reviewed_notification,
        )

        user = request.user
        actor_name = f"{user.first_name} {user.last_name}".strip() or user.email
        revision_id, state = revision.id, str(revision.status)
        if state == DocumentRevision.Status.IN_REVIEW:
            transaction.on_commit(
                lambda: send_document_review_requested_notification(
                    revision_id, actor_name, user.email
                ),
                robust=True,
            )
        elif revision.author_id and revision.author_id != user.id:
            transaction.on_commit(
                lambda: send_document_revision_reviewed_notification(
                    revision_id, state, actor_name
                ),
                robust=True,
            )
    except Exception as e:
        logger.error(
            "Failed to queue document review notification",
            revision_id=revision.id,
            error=e,
        )


def _get_user_lang(request):
    """Get the user's preferred language from their preferences."""
    if hasattr(request, "user") and hasattr(request.user, "get_preferences"):
        return request.user.get_preferences().get("lang", "en")
    return "en"


_PDF_FETCH_MAX_BYTES = 10 * 1024 * 1024
_DATA_URL_FETCHER = (
    URLFetcher(allowed_protocols=("data",), allow_redirects=False)
    if WEASYPRINT_AVAILABLE
    else None
)


# Must be a URLFetcher subclass, not a plain callable: since 70.0 WeasyPrint
# reads `url_fetcher._fail_on_errors` unguarded when a fetch raises, so a bare
# function turns every blocked resource into an AttributeError that escapes the
# URLFetchingError handling and aborts the whole render.
# A configured `ssl_context` is not threaded through: deployments needing a
# custom CA for embedded images won't get it. File an issue if that becomes a
# real need.
class _SafeURLFetcher(URLFetcher if WEASYPRINT_AVAILABLE else object):
    def fetch(self, url, headers=None):
        if url.startswith("data:"):
            return _DATA_URL_FETCHER.fetch(url)
        assert_public_url(url, allowed_schemes=("https",))
        r = requests.get(url, timeout=self._timeout, allow_redirects=False, stream=True)
        try:
            status_code = r.status_code
            final_url = r.url
            content_type = r.headers.get("Content-Type", "application/octet-stream")
            if 300 <= status_code < 400:
                raise BlockedRequestError(f"Redirects not followed: {url}")
            content = r.raw.read(_PDF_FETCH_MAX_BYTES + 1, decode_content=True)
        finally:
            r.close()
        if len(content) > _PDF_FETCH_MAX_BYTES:
            raise BlockedRequestError(f"Response exceeds {_PDF_FETCH_MAX_BYTES} bytes")
        mime = content_type.split(";")[0].strip() or "application/octet-stream"
        return URLFetcherResponse(final_url, content, {"Content-Type": mime})


_safe_url_fetcher = _SafeURLFetcher()


class _BundledFileFetcher(_SafeURLFetcher):
    """The safe fetcher, plus a fixed set of files bundled with the app (the
    Muhkam logo): those exact URLs are read from disk, and every other URL
    goes through the public-https-only checks."""

    def __init__(self, files, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._files = files

    def fetch(self, url, headers=None):
        bundled = self._files.get(url)
        if bundled:
            path, mime = bundled
            return URLFetcherResponse(url, path.read_bytes(), {"Content-Type": mime})
        return super().fetch(url, headers)

_MERMAID_BLOCK_RE = re.compile(
    r'<pre><code class="language-mermaid">(.*?)</code></pre>', re.DOTALL
)
MERMAID_MAX_BLOCKS_PER_DOCUMENT = 20
MERMAID_MAX_CHARS_PER_DOCUMENT = 100_000


def _render_mermaid_blocks(content_html: str) -> str:
    """Swap mermaid code blocks for rendered SVG; blocks that fail to render or exceed
    the per-document budget stay as code."""
    budget = {
        "blocks": MERMAID_MAX_BLOCKS_PER_DOCUMENT,
        "chars": MERMAID_MAX_CHARS_PER_DOCUMENT,
    }

    def replace(match):
        source = html.unescape(match.group(1))
        if budget["blocks"] <= 0 or len(source) > budget["chars"]:
            return match.group(0)
        budget["blocks"] -= 1
        budget["chars"] -= len(source)
        svg = render_mermaid_svg(source)
        if svg is None:
            return match.group(0)
        return f'<div class="mermaid-diagram">{svg.decode()}</div>'

    return _MERMAID_BLOCK_RE.sub(replace, content_html)


class DocumentContainerFilter(GenericFilterSet):
    # Container status = its default-locale document's current-revision status
    # (matches the `status` shown in the read serializer / table).
    status = df.MultipleChoiceFilter(
        choices=DocumentRevision.Status.choices, method="filter_status"
    )
    source = df.MultipleChoiceFilter(
        choices=DocumentRevision.Source.choices, method="filter_source"
    )

    class Meta:
        model = DocumentContainer
        fields = [
            "document_type",
            "folder",
            "classification",
            "filtering_labels",
            "policies",
            "applied_controls",
            "task_templates",
            "processings",
            "assets",
            "genericcollection",
        ]

    def _visible_state(self, queryset):
        ids = full_view_ids(self.request, DocumentContainer)
        if ids is None:
            return queryset
        return queryset.filter(
            models.Q(id__in=ids)
            | models.Q(
                documents__default_locale=True,
                documents__current_revision__status=DocumentRevision.Status.PUBLISHED,
            )
        )

    def filter_status(self, queryset, name, value):
        if not value:
            return queryset
        return self._visible_state(
            queryset.filter(
                documents__default_locale=True,
                documents__current_revision__status__in=value,
            )
        ).distinct()

    def filter_source(self, queryset, name, value):
        if not value:
            return queryset
        return self._visible_state(
            queryset.filter(
                documents__default_locale=True,
                documents__current_revision__source__in=value,
            )
        ).distinct()


class DocumentContainerViewSet(PublishedReadMixin, BaseModelViewSet):
    """
    API endpoint that allows document containers (the language-independent
    identity of a managed document) to be viewed or edited.
    """

    model = DocumentContainer
    permission_classes = [IsAuthenticated, DocumentRBACPermissions]
    filterset_class = DocumentContainerFilter
    search_fields = ["name", "ref_id"]
    serializers_module = "doc_management.serializers"

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "classification")
            .prefetch_related(
                "policies",
                "applied_controls",
                "task_templates",
                "processings",
                "assets",
                "reviewers",
                models.Prefetch(
                    "documents",
                    # `revisions` feeds pending_revision in the serializer;
                    # `catalog` reuses this queryset for five more fields, so
                    # restricting it here turns each of those into its own query.
                    queryset=ManagedDocument.objects.select_related(
                        "current_revision"
                    ).prefetch_related(
                        models.Prefetch(
                            "revisions",
                            queryset=DocumentRevision.objects.defer("content"),
                        )
                    ),
                ),
            )
        )

    @action(detail=False, name="Get document type choices")
    def document_type(self, request):
        return Response(
            [
                {"value": v, "label": str(label)}
                for v, label in DocumentContainer.DocumentType.choices
            ]
        )

    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(
            [
                {"value": v, "label": str(label)}
                for v, label in DocumentRevision.Status.choices
            ]
        )

    @action(detail=False, name="Get source choices")
    def source(self, request):
        return Response(
            [
                {"value": v, "label": str(label)}
                for v, label in DocumentRevision.Source.choices
            ]
        )

    @action(detail=True, methods=["get"])
    def references(self, request, pk=None):
        """Computed doc-to-doc references for a container: outgoing (this links
        to) and incoming (linked from)."""
        container = self.get_object()
        accessible = readable_ids(request.user, DocumentContainer)

        def shown(src_id, tgt_id):
            if src_id not in accessible:
                return False
            if has_full_view(request, DocumentContainer, src_id):
                return True
            return DocumentRevision.objects.filter(
                document__container_id=src_id,
                status=DocumentRevision.Status.PUBLISHED,
                content__contains=f"document:{tgt_id}",
            ).exists()

        outgoing = [
            {"id": str(r.target_container_id), "str": r.target_container.name}
            for r in container.outgoing_references.select_related("target_container")
            if r.target_container_id in accessible
            and shown(container.id, r.target_container_id)
        ]
        incoming = [
            {"id": str(r.source_container_id), "str": r.source_container.name}
            for r in container.incoming_references.select_related("source_container")
            if shown(r.source_container_id, container.id)
        ]
        return Response({"references": outgoing, "referenced_by": incoming})

    @action(detail=False, methods=["get"])
    def catalog(self, request):
        """Reading catalog: one entry per container that has at least one
        published revision, with the latest published revision per locale."""
        containers = (
            self.get_queryset()
            .select_related("classification")
            .prefetch_related("documents__revisions", "folder")
            .distinct()
        )
        result = []
        for c in containers:
            languages = []
            for doc in c.documents.all():
                # Use the prefetched revisions; filter()/order_by() would re-query.
                published = [
                    r
                    for r in doc.revisions.all()
                    if r.status == DocumentRevision.Status.PUBLISHED
                ]
                pub = max(published, key=lambda r: r.version_number, default=None)
                if pub:
                    languages.append(
                        {
                            "locale": doc.locale,
                            "default_locale": doc.default_locale,
                            "document_id": str(doc.id),
                            "revision_id": str(pub.id),
                            "version_number": pub.version_number,
                            "published_at": pub.published_at,
                            "source": pub.source,
                            "has_pdf": bool(pub.pdf_snapshot),
                            "has_file": bool(pub.file),
                            "url": pub.url,
                        }
                    )
            if not languages:
                continue
            languages.sort(key=lambda x: (not x["default_locale"], x["locale"]))
            result.append(
                {
                    "id": str(c.id),
                    "ref_id": c.ref_id,
                    "name": c.name,
                    "document_type": c.document_type,
                    "folder": {"id": str(c.folder_id), "str": c.folder.name}
                    if c.folder_id
                    else None,
                    "classification": {
                        "abbreviation": c.classification.abbreviation,
                        "hexcolor": c.classification.hexcolor,
                        "name": c.classification.label,
                    }
                    if c.classification_id
                    else None,
                    "languages": languages,
                }
            )
        return Response(result)

    @action(
        detail=False,
        methods=["post"],
        url_path="upload",
        parser_classes=[MultiPartParser, FormParser],
    )
    def upload(self, request):
        """Create a document from an uploaded file, bypassing the markdown editor.
        The file is stored as a published 'uploaded' revision so it appears in the
        reading catalog immediately."""
        upload = request.data.get("file")
        if not upload:
            return Response({"file": "Required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_file_size(upload)
            validate_file_name(upload)
        except DjangoValidationError as e:
            return Response({"file": e.messages}, status=status.HTTP_400_BAD_REQUEST)

        folder_id = request.data.get("folder")
        try:
            folder = Folder.objects.get(id=folder_id)
        except (Folder.DoesNotExist, DjangoValidationError, ValueError):
            return Response(
                {"folder": "Required / not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )

        document_type = (
            request.data.get("document_type") or DocumentContainer.DocumentType.POLICY
        )
        if document_type not in DocumentContainer.DocumentType.values:
            return Response(
                {"document_type": "Invalid."}, status=status.HTTP_400_BAD_REQUEST
            )

        with transaction.atomic():
            container = DocumentContainer.objects.create(
                document_type=document_type,
                name=request.data.get("name") or getattr(upload, "name", ""),
                folder=folder,
            )
            document = ManagedDocument.objects.create(
                container=container,
                locale=request.data.get("locale") or "en",
                default_locale=True,
            )
            # Starts as a draft — goes through the same review/publish lifecycle
            # as authored documents.
            revision = DocumentRevision.objects.create(
                document=document,
                version_number=1,
                source=DocumentRevision.Source.UPLOADED,
                file=upload,
                status=DocumentRevision.Status.DRAFT,
                author=request.user if request.user.is_authenticated else None,
            )
            document.current_revision = revision
            document.save()
        return Response(
            DocumentContainerReadSerializer(
                container, context={"request": request}
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"], url_path="link")
    def link(self, request):
        """Create a document that points at an external URL, versioned and
        lifecycle-managed like authored/uploaded documents."""
        from django.core.validators import URLValidator

        url = (request.data.get("url") or "").strip()
        try:
            URLValidator(schemes=["http", "https"])(url)
        except DjangoValidationError:
            return Response(
                {"url": "Enter a valid http(s) URL."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        folder_id = request.data.get("folder")
        try:
            folder = Folder.objects.get(id=folder_id)
        except (Folder.DoesNotExist, DjangoValidationError, ValueError):
            return Response(
                {"folder": "Required / not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )

        document_type = (
            request.data.get("document_type") or DocumentContainer.DocumentType.POLICY
        )
        if document_type not in DocumentContainer.DocumentType.values:
            return Response(
                {"document_type": "Invalid."}, status=status.HTTP_400_BAD_REQUEST
            )

        with transaction.atomic():
            container = DocumentContainer.objects.create(
                document_type=document_type,
                name=request.data.get("name") or "",
                folder=folder,
            )
            document = ManagedDocument.objects.create(
                container=container,
                locale=request.data.get("locale") or "en",
                default_locale=True,
            )
            revision = DocumentRevision.objects.create(
                document=document,
                version_number=1,
                source=DocumentRevision.Source.LINK,
                url=url,
                status=DocumentRevision.Status.DRAFT,
                author=request.user if request.user.is_authenticated else None,
            )
            document.current_revision = revision
            document.save()
        return Response(
            DocumentContainerReadSerializer(
                container, context={"request": request}
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"], url_path="draft-pdf")
    def draft_pdf(self, request):
        """The drafting page's Export PDF: the draft's Markdown as a styled PDF,
        right to left for Arabic and left to right for English, for someone
        allowed to add documents in `folder`."""
        import html as html_lib

        from core.branding import cairo_font_path, logo_reversed_png_path
        from weasyprint import CSS
        from weasyprint.text.fonts import FontConfiguration

        if not WEASYPRINT_AVAILABLE:
            return Response(
                {"error": "PDF export is not available on this server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            folder = Folder.objects.get(id=request.data.get("folder"))
        except (Folder.DoesNotExist, DjangoValidationError, ValueError, TypeError):
            return Response({"folder": "Required / not found."}, status=status.HTTP_400_BAD_REQUEST)
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )
        # The page sends the draft as HTML, already rendered and sanitized from
        # its Markdown (the frontend's own Markdown renderer): no Markdown
        # library is needed here. Resources it points at go through the safe
        # fetcher (public https only), and no script ever runs in WeasyPrint.
        content_html = str(request.data.get("html") or "")
        if not content_html.strip():
            return Response({"error": "There is no draft to export."}, status=status.HTTP_400_BAD_REQUEST)
        if len(content_html) > 800_000:
            return Response({"error": "The draft is too long to export."}, status=status.HTTP_400_BAD_REQUEST)
        locale = "ar" if str(request.data.get("locale") or "").lower().startswith("ar") else "en"
        title = str(request.data.get("title") or "").strip()[:300] or "Document"
        # Never trust markup the renderer would act on, even from the page.
        content_html = re.sub(
            r"<(script|style|iframe|object|embed|link|meta)\b.*?(</\1>|/?>)",
            "",
            content_html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        # The draft's own leading "# Title" becomes the PDF's title.
        first = re.match(r"^\s*<h1>(.*?)</h1>", content_html, flags=re.DOTALL)
        if first:
            content_html = content_html[first.end():]
            heading = html_lib.unescape(re.sub(r"<[^>]+>", "", first.group(1))).strip()
            if heading:
                title = heading[:300]
        # "✎" lines (what still has to be supplied) are shown as notes.
        content_html = re.sub(
            r"<p>(\s*✎)",
            r'<p class="todo">\1',
            content_html,
        )
        sections = len(re.findall(r"<h2[ >]", content_html))
        # The direction follows the text itself, not the tab it was exported
        # from: mostly Arabic letters means right to left and Arabic labels.
        text_only = re.sub(r"<[^>]+>", " ", content_html + " " + title)
        arabic_letters = len(re.findall(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]", text_only))
        latin_letters = len(re.findall(r"[A-Za-z]", text_only))
        if arabic_letters or latin_letters:
            locale = "ar" if arabic_letters >= latin_letters else "en"
        arabic = locale == "ar"
        tz = get_report_timezone()
        html_string = render_to_string(
            "doc_management/draft_pdf.html",
            {
                "title": title,
                "lang": locale,
                "dir": "rtl" if arabic else "ltr",
                "date": timezone.now().astimezone(tz).strftime("%Y-%m-%d"),
                "content_html": content_html,
                "eyebrow": "وثيقة دليل" if arabic else "Evidence document",
                "language_name": "العربية" if arabic else "English",
                "sections": (
                    (f"{sections} أقسام" if arabic else f"{sections} sections")
                    if sections
                    else ""
                ),
                "generated_by": "أُنشئ بواسطة مُحكم GRC" if arabic else "Generated by Muhkam GRC",
                "page_word": "صفحة" if arabic else "Page",
                "of_word": "من" if arabic else "of",
            },
        )
        # Cairo is registered through WeasyPrint's own font setup (the same in
        # every WeasyPrint version), as a regular and a bold face of one file.
        font_config = FontConfiguration()
        stylesheets = []
        font_file = cairo_font_path()
        if font_file.is_file():
            font_url = font_file.resolve().as_uri()
            stylesheets.append(
                CSS(
                    string=(
                        f"@font-face {{ font-family: 'Cairo'; src: url('{font_url}'); font-weight: 400; }}"
                        f"@font-face {{ font-family: 'Cairo'; src: url('{font_url}'); font-weight: 700; }}"
                    ),
                    font_config=font_config,
                )
            )
        logo_file = logo_reversed_png_path()
        fetcher = _safe_url_fetcher
        if logo_file.is_file():
            logo_url = logo_file.resolve().as_uri()
            stylesheets.append(
                CSS(
                    string=(
                        ".brand-logo { background: url('%s') no-repeat; background-size: contain;"
                        " background-position: %s center; }"
                        % (logo_url, "right" if arabic else "left")
                    )
                )
            )
            fetcher = _BundledFileFetcher({logo_url: (logo_file, "image/png")})
        pdf = HTML(string=html_string, url_fetcher=fetcher).write_pdf(
            stylesheets=stylesheets, font_config=font_config
        )
        response = HttpResponse(pdf, content_type="application/pdf")
        filename = slugify(title, allow_unicode=False) or "document"
        response["Content-Disposition"] = f'attachment; filename="{filename}.{locale}.pdf"'
        return response

    @action(detail=False, methods=["get", "post"], url_path="assist")
    def assist(self, request):
        """AI help while drafting. GET says whether AI is configured; POST runs
        `chat` (the assistant) or `translate` for someone allowed to add
        documents in `folder`."""
        from automation.workflows.ai_provider import (
            NoLLMAvailable,
            TruncatedCompletion,
            ai_available,
        )

        from . import assist as assist_lib

        if request.method == "GET":
            return Response({"available": ai_available()})

        folder_id = request.data.get("folder")
        try:
            folder = Folder.objects.get(id=folder_id)
        except (Folder.DoesNotExist, DjangoValidationError, ValueError):
            return Response(
                {"folder": "Required / not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )

        from . import rag

        mode = request.data.get("mode")
        context = request.data.get("context")
        try:
            if mode == "chat":
                messages = request.data.get("messages")
                answer = assist_lib.chat(
                    messages,
                    rag.augment_context(
                        context, request.user, rag.chat_queries(messages, context)
                    ),
                )
                body = {"reply": answer["reply"], "sources": answer.get("sources", [])}
                if answer["draft"]:
                    body["draft"] = answer["draft"]
                if answer.get("outline"):
                    body["outline"] = answer["outline"]
                return Response(body)
            if mode == "translate":
                content = assist_lib.translate(
                    request.data.get("content"), request.data.get("target_locale")
                )
                return Response({"content": content})
            if mode == "outline":
                sections = assist_lib.outline(
                    rag.augment_context(
                        context, request.user, rag.requirement_queries(context)
                    ),
                    template_sections=request.data.get("template_sections"),
                    locale=request.data.get("locale") or "en",
                )
                return Response({"sections": sections})
            if mode == "draft":
                sections = request.data.get("sections")
                content = assist_lib.draft(
                    rag.augment_context(
                        context, request.user, rag.section_queries(sections, context)
                    ),
                    sections,
                    locale=request.data.get("locale") or "en",
                    style=request.data.get("style") or "",
                    words=request.data.get("words") or 800,
                )
                return Response({"content": content})
            if mode == "index":
                from . import library_files

                upload = request.FILES.get("file")
                result = assist_lib.index_file(upload)
                # The file is also indexed in Gemini File Search (like an
                # evidence file), for retrieval while drafting.
                indexed = library_files.register_upload(upload, request.user, folder)
                return Response({**result, **library_files.payload(indexed)})
            if mode == "insert":
                section = request.data.get("section") or ""
                section_text = (
                    str(context.get("section_text") or "")[:600]
                    if isinstance(context, dict)
                    else ""
                )
                return Response(
                    assist_lib.insert(
                        rag.augment_source(
                            request.data.get("source"),
                            context,
                            request.user,
                            f"{section} {section_text}".strip(),
                        ),
                        request.data.get("format"),
                        section=section,
                        context=context,
                        locale=request.data.get("locale") or "en",
                    )
                )
            if mode == "selection":
                selection = request.data.get("selection")
                instruction = request.data.get("instruction") or ""
                markdown = assist_lib.selection(
                    selection,
                    request.data.get("action"),
                    style=request.data.get("style") or "",
                    instruction=instruction,
                    context=rag.augment_context(
                        context,
                        request.user,
                        [f"{instruction} {str(selection or '')[:1000]}".strip()],
                    ),
                )
                return Response({"markdown": markdown})
            return Response(
                {
                    "mode": "Must be 'chat', 'translate', 'outline', 'draft', "
                    "'index', 'insert' or 'selection'."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except assist_lib.AssistInputError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except NoLLMAvailable:
            return Response(
                {"error": "AI is not configured on this server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except TruncatedCompletion:
            return Response(
                {"error": "The AI answer was cut off. Try a shorter request."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception:
            logger.exception("document assist failed", mode=mode)
            return Response(
                {"error": "The AI service failed. Try again later."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

    # --- Draft library (before the document exists) ------------------------------

    @action(
        detail=False,
        methods=["get", "put"],
        url_path=r"drafts/(?P<workspace_id>[0-9a-fA-F-]{36})/library",
    )
    def draft_library(self, request, workspace_id=None):
        """GET: the draft's saved library ({library_saved, sources}); empty for
        a draft never saved. PUT {folder, sources}: replace it (every add and
        removal on the drafting page). Private to the draft's author."""
        from . import assistant_sessions as sessions_lib

        if request.method == "GET":
            return Response(
                sessions_lib.library_payload(
                    sessions_lib.own_workspace(workspace_id, request.user)
                )
            )
        try:
            folder = Folder.objects.get(id=request.data.get("folder"))
        except (Folder.DoesNotExist, DjangoValidationError, ValueError):
            return Response(
                {"folder": "Required / not found."}, status=status.HTTP_400_BAD_REQUEST
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            workspace = sessions_lib.workspace_for_write(workspace_id, folder, request.user)
            sessions_lib.replace_workspace_library(
                workspace, request.user, request.data.get("sources")
            )
        except sessions_lib.SessionInputError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        from . import rag

        rag.ensure_indexed(workspace, request.user)
        return Response(sessions_lib.library_payload(workspace))

    @action(
        detail=False,
        methods=["get", "put"],
        url_path=r"drafts/(?P<workspace_id>[0-9a-fA-F-]{36})/state",
    )
    def draft_state(self, request, workspace_id=None):
        """GET: the drafting page as its author left it ({state, session}).
        PUT {folder, state}: keep it (saved as the author writes)."""
        from . import assistant_sessions as sessions_lib

        if request.method == "GET":
            workspace = sessions_lib.own_workspace(workspace_id, request.user)
            return Response(sessions_lib.state_payload(workspace, request.user))
        try:
            folder = Folder.objects.get(id=request.data.get("folder"))
        except (Folder.DoesNotExist, DjangoValidationError, ValueError):
            return Response(
                {"folder": "Required / not found."}, status=status.HTTP_400_BAD_REQUEST
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            # The drafting page keeps its state once the document exists too:
            # the document is created as a draft while it is written (for its
            # version history and autosave) and stays one until sent for review.
            workspace = sessions_lib.workspace_for_write(workspace_id, folder, request.user)
            sessions_lib.save_workspace_state(workspace, request.data.get("state"))
        except sessions_lib.SessionInputError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"saved": True})

    # --- Review as a reader ------------------------------------------------------

    @action(
        detail=False,
        methods=["get", "post"],
        url_path=r"drafts/(?P<workspace_id>[0-9a-fA-F-]{36})/reviews",
    )
    def draft_reviews(self, request, workspace_id=None):
        """GET: the draft's reviews, newest first. POST {folder, role, locale,
        context}: the AI reads the draft as that reader and leaves comments.
        POST {folder, comment: {quote, text}}: the author's own comment.
        Private to the draft's author."""
        from automation.workflows.ai_provider import NoLLMAvailable, TruncatedCompletion

        from . import assistant_sessions as sessions_lib
        from . import reviews as reviews_lib
        from .assist import AssistInputError

        if request.method == "GET":
            workspace = sessions_lib.own_workspace(workspace_id, request.user)
            reviews = workspace.reviews.all() if workspace else []
            return Response({"reviews": [reviews_lib.review_payload(r) for r in reviews]})
        try:
            folder = Folder.objects.get(id=request.data.get("folder"))
        except (Folder.DoesNotExist, DjangoValidationError, ValueError):
            return Response(
                {"folder": "Required / not found."}, status=status.HTTP_400_BAD_REQUEST
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )
        role = str(request.data.get("role") or "")
        locale = str(request.data.get("locale") or "en")
        try:
            workspace = sessions_lib.workspace_for_write(workspace_id, folder, request.user)
            note = request.data.get("comment")
            if isinstance(note, dict):
                # The author's own comment on a passage (the selection toolbar):
                # kept beside the AI readers' comments, with no AI call.
                role = "author"
                result = reviews_lib.author_comment(note.get("quote"), note.get("text"))
            else:
                from . import rag

                context = request.data.get("context")
                result = reviews_lib.run_review(
                    role,
                    rag.augment_context(context, request.user, rag.draft_queries(context)),
                    locale,
                )
        except (sessions_lib.SessionInputError, AssistInputError) as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except NoLLMAvailable:
            return Response(
                {"error": "AI is not configured on this server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except TruncatedCompletion:
            return Response(
                {"error": "The AI answer was cut off. Try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception:
            logger.exception("document review failed", role=role)
            return Response(
                {"error": "The AI service failed. Try again later."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        review = reviews_lib.save_review(workspace, request.user, role, locale, result)
        return Response(reviews_lib.review_payload(review), status=status.HTTP_201_CREATED)

    @action(
        detail=False,
        methods=["patch"],
        url_path=r"drafts/(?P<workspace_id>[0-9a-fA-F-]{36})/reviews/(?P<review_id>[0-9a-fA-F-]{36})",
    )
    def draft_review(self, request, workspace_id=None, review_id=None):
        """PATCH {comment, status}: close or reopen one comment."""
        from . import assistant_sessions as sessions_lib
        from . import reviews as reviews_lib
        from .assist import AssistInputError

        workspace = sessions_lib.own_workspace(workspace_id, request.user)
        try:
            review = reviews_lib.set_comment_status(
                workspace, review_id, request.data.get("comment"), request.data.get("status")
            )
        except AssistInputError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if review is None:
            return Response({"error": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(reviews_lib.review_payload(review))

    # --- Drafting-assistant sessions -------------------------------------------
    # Before the document exists a session belongs to a folder and is private
    # to its author (who must be allowed to add documents there). Once attached
    # to a document, whoever can see the document reads it; only the author
    # writes, while still allowed to change the document.

    def _session_for_write(self, request, session_id):
        from .models import AssistantSession

        session = (
            AssistantSession.objects.filter(id=session_id, created_by=request.user)
            .select_related("container")
            .first()
        )
        if session is None:
            return None, Response(
                {"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND
            )
        codename = "change_documentcontainer" if session.container_id else "add_documentcontainer"
        folder = session.container.folder if session.container_id else session.folder
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename=codename),
            folder=folder,
        ):
            return None, Response(
                {"error": "You cannot change this session."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return session, None

    @action(detail=False, methods=["get", "post"], url_path="assistant-sessions")
    def assistant_sessions(self, request):
        """GET ?container=<id>: the document's sessions (anyone who can see the
        document). GET ?folder=<id>: your own sessions not yet attached to a
        document. POST {folder, title?, locale?}: start a session."""
        from . import assistant_sessions as sessions_lib
        from .models import AssistantSession

        if request.method == "GET":
            container_id = request.query_params.get("container")
            folder_id = request.query_params.get("folder")
            if container_id:
                try:
                    container = self.get_queryset().filter(id=container_id).first()
                except (DjangoValidationError, ValueError):
                    container = None
                if container is None:
                    return Response(
                        {"error": "Document not found."}, status=status.HTTP_404_NOT_FOUND
                    )
                qs = AssistantSession.objects.filter(container=container)
            elif folder_id:
                qs = AssistantSession.objects.filter(
                    container__isnull=True, folder_id=folder_id, created_by=request.user
                )
            else:
                return Response(
                    {"error": "Give container or folder."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                sessions = list(qs.prefetch_related("messages")[:50])
            except (DjangoValidationError, ValueError):
                sessions = []
            return Response([sessions_lib.session_payload(s) for s in sessions])

        try:
            folder = Folder.objects.get(id=request.data.get("folder"))
        except (Folder.DoesNotExist, DjangoValidationError, ValueError):
            return Response(
                {"folder": "Required / not found."}, status=status.HTTP_400_BAD_REQUEST
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_documentcontainer"),
            folder=folder,
        ):
            return Response(
                {"folder": "You do not have permission to add documents here."},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            outline = sessions_lib.clean_outline(request.data.get("outline") or [])
        except sessions_lib.SessionInputError as e:
            return Response({"outline": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        workspace = sessions_lib.own_workspace(request.data.get("workspace"), request.user)
        if workspace is None and request.data.get("workspace"):
            try:
                workspace = sessions_lib.workspace_for_write(
                    request.data.get("workspace"), folder, request.user
                )
            except sessions_lib.SessionInputError:
                workspace = None
        try:
            scope = sessions_lib.clean_scope(request.data.get("scope"))
        except sessions_lib.SessionInputError as e:
            return Response({"scope": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        summary = ""
        if request.data.get("carry_from"):
            summary = sessions_lib.carried_summary(
                request.user, request.data.get("carry_from"), workspace
            )
        session = AssistantSession.objects.create(
            workspace=workspace,
            folder=folder,
            created_by=request.user,
            title=str(request.data.get("title") or "")[:200],
            locale=str(request.data.get("locale") or "")[:10],
            outline=outline,
            scope=scope,
            summary=summary,
        )
        return Response(
            sessions_lib.session_payload(session), status=status.HTTP_201_CREATED
        )

    @action(
        detail=False,
        methods=["patch"],
        url_path=r"assistant-sessions/(?P<session_id>[0-9a-fA-F-]{36})",
    )
    def assistant_session(self, request, session_id=None):
        """PATCH {title?, status?, outline?}: rename, archive ("New session"),
        or save the session's outline."""
        from . import assistant_sessions as sessions_lib
        from .models import AssistantSession

        session, denied = self._session_for_write(request, session_id)
        if denied:
            return denied
        fields = []
        if "title" in request.data:
            session.title = str(request.data.get("title") or "")[:200]
            fields.append("title")
        if "outline" in request.data:
            try:
                session.outline = sessions_lib.clean_outline(request.data.get("outline"))
            except sessions_lib.SessionInputError as e:
                return Response({"outline": str(e)}, status=status.HTTP_400_BAD_REQUEST)
            fields.append("outline")
        if "status" in request.data:
            if request.data["status"] not in AssistantSession.Status.values:
                return Response(
                    {"status": "Must be active or archived."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if (
                request.data["status"] == AssistantSession.Status.ACTIVE
                and session.container_id
                and AssistantSession.objects.filter(
                    container_id=session.container_id,
                    created_by=request.user,
                    status=AssistantSession.Status.ACTIVE,
                )
                .exclude(id=session.id)
                .exists()
            ):
                return Response(
                    {"status": "You already have an active session on this document."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            session.status = request.data["status"]
            fields.append("status")
        if fields:
            session.save(update_fields=[*fields, "updated_at"])
        return Response(sessions_lib.session_payload(session))

    @action(
        detail=False,
        methods=["post"],
        url_path=r"assistant-sessions/(?P<session_id>[0-9a-fA-F-]{36})/messages",
    )
    def assistant_session_messages(self, request, session_id=None):
        """POST {messages: [{role, content, steps?, edit?, error?}]}: append."""
        from . import assistant_sessions as sessions_lib

        session, denied = self._session_for_write(request, session_id)
        if denied:
            return denied
        try:
            rows = sessions_lib.add_messages(session, request.data.get("messages"))
        except sessions_lib.SessionInputError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            [sessions_lib.message_payload(m) for m in rows],
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=False,
        methods=["patch"],
        url_path=r"assistant-sessions/(?P<session_id>[0-9a-fA-F-]{36})/messages/(?P<message_id>[0-9a-fA-F-]{36})",
    )
    def assistant_session_message(self, request, session_id=None, message_id=None):
        """PATCH {undone}: mark an applied edit as undone (or redone)."""
        from . import assistant_sessions as sessions_lib

        session, denied = self._session_for_write(request, session_id)
        if denied:
            return denied
        msg = session.messages.filter(id=message_id).first()
        if msg is None:
            return Response(
                {"error": "Message not found."}, status=status.HTTP_404_NOT_FOUND
            )
        if "undone" in request.data:
            msg.undone = bool(request.data.get("undone"))
            msg.save(update_fields=["undone", "updated_at"])
        return Response(sessions_lib.message_payload(msg))

    @action(detail=False, methods=["get"], url_path=r"blueprints/(?P<key>[\w-]+)")
    def blueprint(self, request, key=None):
        """One drafting config (sections and side panels) with every locale's
        text, read from doc_management/blueprints/<key>.yaml."""
        from . import blueprints

        config = blueprints.get(key)
        if not config:
            return Response({"error": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(config)

    @action(detail=False, methods=["get"], url_path="blueprints")
    def blueprints(self, request):
        """Every drafting config: evidence, then one per document type."""
        from . import blueprints

        return Response(blueprints.all_configs())

    @action(detail=True, methods=["post"], url_path="link-evidence")
    def link_evidence(self, request, pk=None):
        """Make the document evidence for what it was drafted for: one evidence
        record (made once, then kept up to date) pointing at the document,
        linked to its applied controls and to the requirement assessments in
        its draft context. Returns {evidence, applied_controls,
        requirement_assessments}."""
        from django.conf import settings

        from core.models import Evidence, EvidenceRevision

        container = self.get_object()
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_documentcontainer"),
            folder=container.folder,
        ):
            return Response(
                {"error": "You cannot change this document."},
                status=status.HTTP_403_FORBIDDEN,
            )
        controls = list(container.applied_controls.all())
        ctx = getattr(container, "draft_context", None)
        requirements = list(ctx.requirement_assessments.all()) if ctx else []
        if not controls and not requirements:
            return Response(
                {"evidence": None, "applied_controls": [], "requirement_assessments": []}
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_evidence"),
            folder=container.folder,
        ):
            return Response(
                {"error": "You cannot add evidence in this domain."},
                status=status.HTTP_403_FORBIDDEN,
            )
        locales = sorted(
            {d.locale for d in container.documents.all() if d.locale},
            key=lambda loc: (loc != "ar", loc),
        )
        description = "Document drafted in Documents" + (
            f" · {' + '.join(locales)}" if locales else ""
        )
        link = f"{settings.CISO_ASSISTANT_URL.rstrip('/')}/document-containers/{container.id}"
        with transaction.atomic():
            evidence = container.evidence
            if evidence is None:
                evidence = Evidence.objects.create(
                    name=container.name[:200],
                    description=description,
                    folder=container.folder,
                )
                EvidenceRevision.objects.create(
                    evidence=evidence, folder=container.folder, version=1, link=link
                )
                container.evidence = evidence
                container.save(update_fields=["evidence", "updated_at"])
            else:
                evidence.name = container.name[:200]
                evidence.description = description
                evidence.save(update_fields=["name", "description", "updated_at"])
            for control in controls:
                control.evidences.add(evidence)
            for requirement in requirements:
                requirement.evidences.add(evidence)
        return Response(
            {
                "evidence": str(evidence.id),
                "applied_controls": [str(c.id) for c in controls],
                "requirement_assessments": [str(r.id) for r in requirements],
            }
        )

    @action(detail=True, methods=["get", "post"], url_path="draft-context")
    def draft_context(self, request, pk=None):
        """What a drafted document was made for, and its saved "What this
        document should cover" checklist. POST replaces both."""
        from core.models import AppliedControl, RequirementAssessment

        from . import assistant_sessions as sessions_lib
        from . import blueprints
        from .models import CoverageItem, DocumentDraftContext

        container = self.get_object()  # read access through the viewset's scope

        def payload():
            ctx = getattr(container, "draft_context", None)
            items = container.coverage_items.select_related("requirement")
            return {
                "blueprint": (ctx.blueprint_key or None) if ctx else None,
                "requirement_assessments": [
                    str(i) for i in ctx.requirement_assessments.values_list("id", flat=True)
                ]
                if ctx
                else [],
                "applied_controls": [
                    str(i) for i in ctx.applied_controls.values_list("id", flat=True)
                ]
                if ctx
                else [],
                "coverage_items": [
                    {
                        "id": str(i.id),
                        "refId": i.requirement.ref_id if i.requirement else "",
                        "text": i.text,
                        "source": i.source,
                        "status": i.status,
                        "covered_by_section": i.covered_by_section,
                        "generated_by": i.generated_by,
                    }
                    for i in items
                ],
                "sources": [
                    sessions_lib.source_payload(s) for s in container.sources.all()
                ],
            }

        if request.method == "GET":
            return Response(payload())

        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_documentcontainer"),
            folder=container.folder,
        ):
            return Response(
                {"error": "You cannot change this document."},
                status=status.HTTP_403_FORBIDDEN,
            )

        def readable(model, ids):
            out = []
            for raw in (ids or [])[:50]:
                try:
                    uid = UUID(str(raw))
                except ValueError:
                    continue
                if RoleAssignment.is_object_readable(request.user, model, uid):
                    out.append(uid)
            return out

        ra_ids = readable(RequirementAssessment, request.data.get("requirement_assessments"))
        ac_ids = readable(AppliedControl, request.data.get("applied_controls"))
        ras = list(
            RequirementAssessment.objects.filter(id__in=ra_ids).select_related(
                "requirement"
            )
        )
        by_ref = {ra.requirement.ref_id: ra for ra in ras if ra.requirement.ref_id}
        blueprint_key = str(request.data.get("blueprint") or "")
        if not blueprints.get(blueprint_key):
            blueprint_key = ""

        items = request.data.get("coverage_items") or []
        if not isinstance(items, list):
            return Response(
                {"coverage_items": "Must be a list."}, status=status.HTTP_400_BAD_REQUEST
            )
        raw_sources = request.data.get("sources")
        if raw_sources is not None and not isinstance(raw_sources, list):
            return Response(
                {"sources": "Must be a list."}, status=status.HTTP_400_BAD_REQUEST
            )
        valid = {
            "source": CoverageItem.Source.values,
            "status": CoverageItem.Status.values,
            "generated_by": CoverageItem.GeneratedBy.values,
        }
        with transaction.atomic():
            ctx, _ = DocumentDraftContext.objects.update_or_create(
                container=container,
                defaults={"blueprint_key": blueprint_key},
            )
            if ctx.created_by_id is None and request.user.is_authenticated:
                ctx.created_by = request.user
                ctx.save(update_fields=["created_by"])
            ctx.requirement_assessments.set(ras)
            ctx.applied_controls.set(AppliedControl.objects.filter(id__in=ac_ids))
            ctx.compliance_assessments.set({ra.compliance_assessment_id for ra in ras})

            container.coverage_items.all().delete()
            rows = []
            for order, item in enumerate(items[:100], start=1):
                if not isinstance(item, dict) or not str(item.get("text") or "").strip():
                    continue
                ra = by_ref.get(str(item.get("refId") or ""))
                rows.append(
                    CoverageItem(
                        container=container,
                        requirement=ra.requirement if ra else None,
                        requirement_assessment=ra,
                        text=str(item["text"]).strip()[:300],
                        source=item.get("source")
                        if item.get("source") in valid["source"]
                        else CoverageItem.Source.DESCRIPTION,
                        status=item.get("status")
                        if item.get("status") in valid["status"]
                        else CoverageItem.Status.OPEN,
                        covered_by_section=str(item.get("covered_by_section") or "")[:300],
                        generated_by=item.get("generated_by")
                        if item.get("generated_by") in valid["generated_by"]
                        else CoverageItem.GeneratedBy.RULES,
                        order=order,
                    )
                )
            CoverageItem.objects.bulk_create(rows)
            # The draft's library and assistant sessions now belong to the document.
            workspace = sessions_lib.attach_workspace(
                container, request.user, request.data.get("workspace")
            )
            if workspace is not None:
                if raw_sources is not None:
                    sessions_lib.replace_workspace_library(
                        workspace, request.user, raw_sources
                    )
            else:
                sessions_lib.replace_sources(container, request.user, raw_sources)
            sessions_lib.attach_sessions(
                container, request.user, request.data.get("assistant_sessions")
            )
        return Response(payload())

    @action(detail=False, methods=["post"], url_path="coverage")
    def coverage(self, request):
        """AI checklist for "What this document should cover", from each
        requirement's description, typical evidence, questions and document
        template (see coverage_prompt.py). Only requirement assessments the
        user can read are used."""
        from automation.workflows.ai_provider import NoLLMAvailable, TruncatedCompletion
        from core.models import RequirementAssessment

        from . import coverage_prompt

        ids = request.data.get("requirement_assessments")
        if not isinstance(ids, list) or not ids:
            return Response(
                {"error": "Give at least one requirement assessment."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ids = [str(i) for i in ids[: coverage_prompt.MAX_REQUIREMENTS]]
        try:
            ras = list(
                RequirementAssessment.objects.filter(id__in=ids).select_related(
                    "requirement"
                ).prefetch_related("requirement__document_templates")
            )
        except (ValueError, DjangoValidationError):
            return Response(
                {"error": "Invalid requirement assessment."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ras = [
            ra
            for ra in ras
            if RoleAssignment.is_object_readable(request.user, RequirementAssessment, ra.id)
        ]
        if not ras:
            return Response({"error": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        # Keep the page's order; one entry per requirement.
        order = {i: n for n, i in enumerate(ids)}
        ras.sort(key=lambda ra: order.get(str(ra.id), 0))
        seen, nodes = set(), []
        for ra in ras:
            if ra.requirement_id in seen:
                continue
            seen.add(ra.requirement_id)
            nodes.append(ra.requirement)

        locale = request.data.get("locale") or "en"
        if locale not in coverage_prompt.LANGUAGE_NAMES:
            locale = "en"
        try:
            # Stored per requirement; the AI is asked only where none is stored.
            result = coverage_prompt.stored_or_generated(
                nodes, locale=locale, stored_only=bool(request.data.get("stored_only"))
            )
        except coverage_prompt.CoveragePromptError as e:
            return Response({"error": str(e)}, status=status.HTTP_502_BAD_GATEWAY)
        except NoLLMAvailable:
            return Response(
                {"error": "AI is not configured on this server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except TruncatedCompletion:
            return Response(
                {"error": "The AI answer was cut off. Try fewer requirements."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception:
            logger.exception("document coverage failed")
            return Response(
                {"error": "The AI service failed. Try again later."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(result)

    # ------------------------------------------------------------------ #
    # Carry last cycle's evidence forward (see carry_forward.py)
    # ------------------------------------------------------------------ #

    def _readable_audit(self, request, audit_id, field):
        """The audit with this id if the user may read it, else a Response."""
        from core.models import ComplianceAssessment

        try:
            audit = ComplianceAssessment.objects.select_related("framework").get(
                id=audit_id
            )
        except (ComplianceAssessment.DoesNotExist, DjangoValidationError, ValueError):
            return Response({field: "Not found."}, status=status.HTTP_404_NOT_FOUND)
        if not RoleAssignment.is_object_readable(
            request.user, ComplianceAssessment, audit.id
        ):
            return Response({field: "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return audit

    def _item_reader(self, request):
        from core.models import Evidence

        cache = {}

        def can_view(kind, obj):
            model = Evidence if kind == "evidence" else DocumentContainer
            key = (kind, obj.id)
            if key not in cache:
                cache[key] = RoleAssignment.is_object_readable(
                    request.user, model, obj.id
                )
            return cache[key]

        return can_view

    @action(detail=False, methods=["get"], url_path="carry-forward/scopes")
    def carry_forward_scopes(self, request):
        """The framework sections of an audit, to narrow what is carried."""
        from . import carry_forward

        audit = self._readable_audit(
            request, request.query_params.get("compliance_assessment"), "compliance_assessment"
        )
        if isinstance(audit, Response):
            return audit
        return Response(
            {
                "id": str(audit.id),
                "name": audit.name,
                "status": audit.status,
                "version": audit.version,
                "framework": {"id": str(audit.framework_id), "name": audit.framework.name},
                "scopes": carry_forward.scopes(audit),
            }
        )

    @action(detail=False, methods=["post"], url_path="carry-forward/plan")
    def carry_forward_plan(self, request):
        """Propose how last cycle's evidence maps to this cycle. Changes nothing."""
        from . import carry_forward

        source = self._readable_audit(request, request.data.get("source"), "source")
        if isinstance(source, Response):
            return source
        destination = self._readable_audit(
            request, request.data.get("destination"), "destination"
        )
        if isinstance(destination, Response):
            return destination
        limit_to = None
        control_id = request.data.get("applied_control")
        ra_id = request.data.get("requirement_assessment")
        if control_id or ra_id:
            from core.models import AppliedControl, RequirementAssessment

            ras = RequirementAssessment.objects.filter(compliance_assessment=destination)
            try:
                if control_id:
                    if not RoleAssignment.is_object_readable(
                        request.user, AppliedControl, UUID(str(control_id))
                    ):
                        return Response(
                            {"applied_control": "Not found."},
                            status=status.HTTP_404_NOT_FOUND,
                        )
                    ras = ras.filter(applied_controls__id=control_id)
                if ra_id:
                    ras = ras.filter(id=ra_id)
                limit_to = {str(i) for i in ras.values_list("id", flat=True)}
            except (ValueError, DjangoValidationError):
                return Response(
                    {"error": "Invalid control or requirement."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        try:
            data = carry_forward.plan(
                source,
                destination,
                source_scope=request.data.get("source_scope") or "",
                destination_scope=request.data.get("destination_scope") or "",
                take=request.data.get("take") or "both",
                approved_only=bool(request.data.get("approved_only", True)),
                can_view=self._item_reader(request),
                limit_to=limit_to,
            )
        except carry_forward.CarryForwardError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(data)

    @action(detail=False, methods=["post"], url_path="carry-forward/run")
    def carry_forward_run(self, request):
        """Carry out the confirmed "duplicate" rows into the destination audit."""
        from . import carry_forward

        destination = self._readable_audit(
            request, request.data.get("destination"), "destination"
        )
        if isinstance(destination, Response):
            return destination
        needed = ["change_requirementassessment"]
        if request.data.get("create_as") == carry_forward.CREATE_DRAFTS:
            needed += ["add_evidence", "add_documentcontainer"]
        else:
            needed += ["change_documentcontainer"]
        for codename in needed:
            if not RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename=codename),
                folder=destination.folder,
            ):
                return Response(
                    {"error": "You cannot add evidence to this audit."},
                    status=status.HTTP_403_FORBIDDEN,
                )
        try:
            results = carry_forward.run(
                destination,
                request.data.get("rows"),
                create_as=request.data.get("create_as") or "",
                year_label=request.data.get("year_label") or "",
                user=request.user,
                can_view_item=self._item_reader(request),
            )
        except carry_forward.CarryForwardError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"results": results})

    @action(detail=False, methods=["post"], url_path="carry-forward/recheck")
    def carry_forward_recheck(self, request):
        """Ask the AI to review the proposed actions against supplied documents."""
        from automation.workflows.ai_provider import NoLLMAvailable, TruncatedCompletion

        from . import carry_forward

        destination = self._readable_audit(
            request, request.data.get("destination"), "destination"
        )
        if isinstance(destination, Response):
            return destination
        try:
            suggestions = carry_forward.recheck(
                request.data.get("rows"), request.data.get("documents")
            )
        except carry_forward.CarryForwardError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except NoLLMAvailable:
            return Response(
                {"error": "AI is not configured on this server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except TruncatedCompletion:
            return Response(
                {"error": "The AI answer was cut off. Use fewer rows or shorter documents."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception:
            logger.exception("carry-forward recheck failed")
            return Response(
                {"error": "The AI service failed. Try again later."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({"suggestions": suggestions})

    @action(
        detail=True,
        methods=["post"],
        url_path="add-locale",
        parser_classes=[JSONParser, MultiPartParser, FormParser],
    )
    def add_locale(self, request, pk=None):
        """Add a new locale variant to this container with its first revision
        (link or uploaded) in a single transaction. Atomic on purpose: creating
        the locale document and then attaching the link/file as two calls could
        leave an orphaned empty authored document if the second call failed."""
        from django.core.validators import URLValidator

        # get_object() enforces add_documentcontainer on the container's folder.
        container = self.get_object()

        locale = (request.data.get("locale") or "").strip()
        if not locale:
            return Response({"locale": "Required."}, status=status.HTTP_400_BAD_REQUEST)

        source = request.data.get("source")
        if source == DocumentRevision.Source.LINK:
            url = (request.data.get("url") or "").strip()
            try:
                URLValidator(schemes=["http", "https"])(url)
            except DjangoValidationError:
                return Response(
                    {"url": "Enter a valid http(s) URL."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            revision_fields = {"source": DocumentRevision.Source.LINK, "url": url}
        elif source == DocumentRevision.Source.UPLOADED:
            upload = request.data.get("file")
            if not upload:
                return Response(
                    {"file": "Required."}, status=status.HTTP_400_BAD_REQUEST
                )
            try:
                validate_file_size(upload)
                validate_file_name(upload)
            except DjangoValidationError as e:
                return Response(
                    {"file": e.messages}, status=status.HTTP_400_BAD_REQUEST
                )
            revision_fields = {
                "source": DocumentRevision.Source.UPLOADED,
                "file": upload,
            }
        else:
            return Response(
                {"source": "Must be 'link' or 'uploaded'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            siblings = ManagedDocument.objects.select_for_update().filter(
                container=container
            )
            if siblings.filter(locale=locale).exists():
                return Response(
                    {"locale": "This language already exists."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            document = ManagedDocument.objects.create(
                container=container,
                locale=locale,
                folder=container.folder,
                default_locale=not siblings.exists(),
            )
            revision = DocumentRevision.objects.create(
                document=document,
                version_number=1,
                status=DocumentRevision.Status.DRAFT,
                author=request.user if request.user.is_authenticated else None,
                **revision_fields,
            )
            document.current_revision = revision
            document.save()
        return Response(
            {
                "id": str(document.id),
                "locale": document.locale,
                "revision_id": str(revision.id),
            },
            status=status.HTTP_201_CREATED,
        )


class ManagedDocumentViewSet(PublishedReadMixin, BaseModelViewSet):
    """
    API endpoint that allows managed documents to be viewed or edited.
    """

    model = ManagedDocument
    permission_classes = [IsAuthenticated, DocumentRBACPermissions]
    filterset_fields = [
        "container",
        "folder",
        "locale",
        "container__policies",
        "container__document_type",
    ]
    serializers_module = "doc_management.serializers"

    @action(detail=False, methods=["get"])
    def templates(self, request):
        """List available document templates (DB-backed) for a language, falling
        back to English when the requested language has none."""
        lang = request.query_params.get("lang") or _get_user_lang(request)
        document_type = request.query_params.get("document_type")

        # Folder-scope to templates the user can access; built-ins are the shared
        # library and stay visible regardless of domain.
        # TODO(revisit): custom templates in Global aren't shared to domain-only
        # users (only built-ins are). If Global should act as a shared library,
        # also OR in root-folder templates here.
        accessible_ids = RoleAssignment.get_viewable_object_ids(
            request.user, DocumentTemplate
        )

        def for_locale(locale):
            qs = DocumentTemplate.objects.filter(locale=locale).filter(
                models.Q(id__in=accessible_ids) | models.Q(builtin=True)
            )
            if document_type:
                qs = qs.filter(document_type=document_type)
            return qs

        # Fall back to English per (locale, type), not all-or-nothing: an English
        # template of the requested type shows even when the locale has other types.
        qs = for_locale(lang)
        if not qs.exists() and lang != "en":
            qs = for_locale("en")
        templates = [
            {
                "id": t.ref_id,
                "title": t.name,
                "description": t.description,
                "provider": t.provider,
                "lang": t.locale,
                "document_type": t.document_type,
                "builtin": t.builtin,
            }
            for t in qs.order_by("name")
        ]
        return Response(templates)

    @action(
        detail=True,
        methods=["post"],
        url_path="upload-image",
        parser_classes=[MultiPartParser, FormParser, FileUploadParser],
    )
    def upload_image(self, request, pk=None):
        """Upload an image file and attach it to this document."""
        document = self.get_object()
        # FileUploadParser puts file in request.data['file'], MultiPartParser in request.FILES['file']
        uploaded_file = request.FILES.get("file") or request.data.get("file")
        if not uploaded_file:
            return Response(
                {"error": "No file provided."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Only allow safe raster image formats (no SVG/HTML which could be XSS vectors)
        ALLOWED_IMAGE_TYPES = {
            "image/png",
            "image/jpeg",
            "image/gif",
            "image/webp",
        }
        content_type = (uploaded_file.content_type or "").lower()
        if content_type not in ALLOWED_IMAGE_TYPES:
            return Response(
                {"error": "Only PNG, JPEG, GIF, and WebP images are allowed."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        attachment = DocumentAttachment(
            document=document,
            file=uploaded_file,
            uploaded_by=request.user,
        )
        try:
            attachment.full_clean()
        except DjangoValidationError as e:
            messages = []
            if hasattr(e, "message_dict"):
                for field_messages in e.message_dict.values():
                    messages.extend(field_messages)
            elif hasattr(e, "messages"):
                messages = e.messages
            else:
                messages = [str(e.message)]
            return Response(
                {"error": " ".join(messages)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        attachment.save()
        return Response(
            {
                "id": str(attachment.id),
                "url": f"/document-attachments/{attachment.id}/file/",
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="create-new-draft")
    def create_new_draft(self, request, pk=None):
        """Create a new draft revision cloned from the current revision."""
        from django.db import transaction

        document = self.get_object()
        source = document.current_revision
        if not source:
            source = document.revisions.first()
        content = source.content if source else ""

        with transaction.atomic():
            # Lock existing revisions to serialize draft creation and version numbering
            revisions_qs = DocumentRevision.objects.select_for_update().filter(
                document=document
            )
            if revisions_qs.filter(status=DocumentRevision.Status.DRAFT).exists():
                return Response(
                    {"error": "A draft revision already exists for this document."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            max_version = (
                revisions_qs.aggregate(models.Max("version_number"))[
                    "version_number__max"
                ]
                or 0
            )
            revision = DocumentRevision.objects.create(
                document=document,
                version_number=max_version + 1,
                content=content,
                author=request.user,
                status=DocumentRevision.Status.DRAFT,
            )
        return Response(
            {
                "id": str(revision.id),
                "version_number": revision.version_number,
                "status": revision.status,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="upload-revision",
        parser_classes=[MultiPartParser, FormParser],
    )
    def upload_revision(self, request, pk=None):
        """Upload a file as a new draft revision — or replace the current draft's
        file. Uploaded revisions follow the same review/publish lifecycle."""
        document = self.get_object()
        upload = request.data.get("file")
        if not upload:
            return Response({"file": "Required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_file_size(upload)
            validate_file_name(upload)
        except DjangoValidationError as e:
            return Response({"file": e.messages}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            revisions_qs = DocumentRevision.objects.select_for_update().filter(
                document=document
            )
            draft = revisions_qs.filter(status=DocumentRevision.Status.DRAFT).first()
            if draft:
                old_file = draft.file if draft.file else None
                draft.source = DocumentRevision.Source.UPLOADED
                draft.content = ""
                draft.file = upload
                draft.save()
                revision = draft
                # Only drop the previous blob once the swap is durably committed.
                if old_file:
                    transaction.on_commit(lambda f=old_file: f.delete(save=False))
            else:
                max_version = (
                    revisions_qs.aggregate(models.Max("version_number"))[
                        "version_number__max"
                    ]
                    or 0
                )
                revision = DocumentRevision.objects.create(
                    document=document,
                    version_number=max_version + 1,
                    source=DocumentRevision.Source.UPLOADED,
                    file=upload,
                    status=DocumentRevision.Status.DRAFT,
                    author=request.user,
                )
            # Don't repoint current_revision at an in-progress draft: it feeds the
            # reader and the container's status, which must stay on the published
            # revision (matches create-new-draft). Only set it for the first one.
            if document.current_revision_id is None:
                document.current_revision = revision
                document.save()
        return Response(
            {
                "id": str(revision.id),
                "version_number": revision.version_number,
                "status": revision.status,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="link-revision")
    def link_revision(self, request, pk=None):
        """Set an external URL as a new draft revision — or replace the current
        draft's URL. Follows the same review/publish lifecycle."""
        from django.core.validators import URLValidator

        document = self.get_object()
        url = (request.data.get("url") or "").strip()
        try:
            URLValidator(schemes=["http", "https"])(url)
        except DjangoValidationError:
            return Response(
                {"url": "Enter a valid http(s) URL."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            revisions_qs = DocumentRevision.objects.select_for_update().filter(
                document=document
            )
            draft = revisions_qs.filter(status=DocumentRevision.Status.DRAFT).first()
            if draft:
                old_file = draft.file if draft.file else None
                draft.source = DocumentRevision.Source.LINK
                draft.content = ""
                draft.file = None
                draft.url = url
                draft.save()
                revision = draft
                if old_file:
                    transaction.on_commit(lambda f=old_file: f.delete(save=False))
            else:
                max_version = (
                    revisions_qs.aggregate(models.Max("version_number"))[
                        "version_number__max"
                    ]
                    or 0
                )
                revision = DocumentRevision.objects.create(
                    document=document,
                    version_number=max_version + 1,
                    source=DocumentRevision.Source.LINK,
                    url=url,
                    status=DocumentRevision.Status.DRAFT,
                    author=request.user,
                )
            # Don't repoint current_revision at an in-progress draft: it feeds the
            # reader and the container's status, which must stay on the published
            # revision (matches create-new-draft). Only set it for the first one.
            if document.current_revision_id is None:
                document.current_revision = revision
                document.save()
        return Response(
            {
                "id": str(revision.id),
                "version_number": revision.version_number,
                "status": revision.status,
            },
            status=status.HTTP_201_CREATED,
        )


class DocumentAttachmentViewSet(PublishedReadMixin, BaseModelViewSet):
    """
    API endpoint for serving document attachment files.
    """

    http_method_names = ["get", "head", "options"]

    model = DocumentAttachment
    permission_classes = [IsAuthenticated, DocumentRBACPermissions]

    @action(detail=True, methods=["get"])
    def file(self, request, pk=None):
        """Serve the attachment file with correct content type."""
        try:
            pk_uuid = UUID(pk)
        except (ValueError, AttributeError):
            return Response(status=status.HTTP_400_BAD_REQUEST)

        object_ids_view = readable_ids(request.user, DocumentAttachment)

        if pk_uuid not in object_ids_view:
            return Response(status=status.HTTP_403_FORBIDDEN)
        attachment = self.get_object()
        if (
            not has_full_view(request, DocumentAttachment, attachment.id)
            and not DocumentRevision.objects.filter(
                document_id=attachment.document_id,
                status=DocumentRevision.Status.PUBLISHED,
                content__contains=str(attachment.id),
            ).exists()
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        if not attachment.file or not attachment.file.storage.exists(
            attachment.file.name
        ):
            return Response(status=status.HTTP_404_NOT_FOUND)
        SAFE_INLINE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
        guessed_type = (
            mimetypes.guess_type(attachment.file.name)[0] or "application/octet-stream"
        )
        # Only serve safe raster images inline; force download for anything else
        if guessed_type in SAFE_INLINE_TYPES:
            content_type = guessed_type
            disposition = "inline"
        else:
            content_type = "application/octet-stream"
            disposition = "attachment"
        filename = slugify(attachment.file.name.split("/")[-1].rsplit(".", 1)[0])
        extension = (
            attachment.file.name.rsplit(".", 1)[-1]
            if "." in attachment.file.name
            else ""
        )
        safe_filename = f"{filename}.{extension}" if extension else filename
        return HttpResponse(
            attachment.file,
            content_type=content_type,
            headers={
                "Content-Disposition": f'{disposition}; filename="{safe_filename}"'
            },
            status=status.HTTP_200_OK,
        )


class DocumentRevisionViewSet(PublishedReadMixin, BaseModelViewSet):
    """
    API endpoint that allows document revisions to be viewed or edited.
    """

    model = DocumentRevision
    permission_classes = [IsAuthenticated, DocumentRBACPermissions]
    filterset_fields = ["document", "status"]
    ordering = ["-version_number"]
    serializers_module = "doc_management.serializers"

    @action(detail=True, methods=["get"])
    def file(self, request, pk=None):
        """Serve an uploaded revision's file (PDF inline, everything else download)."""
        try:
            pk_uuid = UUID(pk)
        except (ValueError, AttributeError):
            return Response(status=status.HTTP_400_BAD_REQUEST)
        object_ids_view = readable_ids(request.user, DocumentRevision)

        if pk_uuid not in object_ids_view:
            return Response(status=status.HTTP_403_FORBIDDEN)
        revision = self.get_object()
        if not revision.file or not revision.file.storage.exists(revision.file.name):
            return Response(status=status.HTTP_404_NOT_FOUND)
        guessed_type = (
            mimetypes.guess_type(revision.file.name)[0] or "application/octet-stream"
        )
        is_pdf = guessed_type == "application/pdf"
        base = slugify(revision.file.name.split("/")[-1].rsplit(".", 1)[0])
        ext = revision.file.name.rsplit(".", 1)[-1] if "." in revision.file.name else ""
        safe_filename = f"{base}.{ext}" if ext else base
        return HttpResponse(
            revision.file,
            content_type="application/pdf" if is_pdf else "application/octet-stream",
            headers={
                "Content-Disposition": (
                    f"{'inline' if is_pdf else 'attachment'}; "
                    f'filename="{safe_filename}"'
                )
            },
            status=status.HTTP_200_OK,
        )

    def perform_update(self, serializer):
        instance = self.get_object()
        # Payload edits are only allowed while a revision is being drafted.
        # Once it is submitted/validated/published, content is frozen — a new
        # version must go through `create-new-draft`. Guards against tampering
        # with an approved/published revision via a direct PATCH.
        if instance.status not in (
            DocumentRevision.Status.DRAFT,
            DocumentRevision.Status.CHANGE_REQUESTED,
        ):
            raise ValidationError(
                {
                    "__all__": "This revision is locked. Create a new draft to make changes."
                }
            )
        # Optimistic concurrency: check updated_at hasn't changed
        expected_updated_at = self.request.data.get("expected_updated_at")
        if expected_updated_at and instance.status == DocumentRevision.Status.DRAFT:
            from django.utils.dateparse import parse_datetime

            expected = parse_datetime(expected_updated_at)
            if expected and instance.updated_at > expected:
                editing_info = ""
                if instance.editing_user and instance.editing_user != self.request.user:
                    editing_info = f" by {instance.editing_user.email}"
                raise ValidationError(
                    {
                        "__all__": f"This revision has been modified{editing_info} since you loaded it. "
                        "Please reload and re-apply your changes."
                    }
                )
        old_content = instance.content
        instance = serializer.save()
        record_document_edit(instance, self.request.user, old_content)

    @action(detail=True, methods=["post"], url_path="start-editing")
    def start_editing(self, request, pk=None):
        """Mark the current user as editing this revision.

        Uses select_for_update to prevent two concurrent requests from both
        believing they acquired the lock (race in the read-check-write path).
        """
        from django.db import transaction

        revision_id = self.get_object().pk
        now = timezone.now()

        with transaction.atomic():
            revision = DocumentRevision.objects.select_for_update().get(pk=revision_id)
            # Check if someone else holds the lock and it hasn't expired
            if (
                revision.editing_user_id
                and revision.editing_user_id != request.user.pk
                and revision.editing_since
                and (now - revision.editing_since).total_seconds() < 600
            ):
                return Response(
                    {
                        "locked": True,
                        "editing_user": {
                            "email": revision.editing_user.email,
                            "first_name": revision.editing_user.first_name,
                            "last_name": revision.editing_user.last_name,
                        },
                        "editing_since": revision.editing_since.isoformat(),
                    }
                )
            revision.editing_user = request.user
            revision.editing_since = now
            revision.save(update_fields=["editing_user", "editing_since"])
        return Response({"locked": False})

    @action(detail=True, methods=["post"], url_path="take-over-editing")
    def take_over_editing(self, request, pk=None):
        """Force-acquire the editing lock, overriding the current editor."""
        revision = self.get_object()
        revision.editing_user = request.user
        revision.editing_since = timezone.now()
        revision.save(update_fields=["editing_user", "editing_since"])
        return Response({"locked": False})

    @action(detail=True, methods=["post"], url_path="stop-editing")
    def stop_editing(self, request, pk=None):
        """Release the editing lock."""
        revision = self.get_object()
        if revision.editing_user == request.user:
            revision.editing_user = None
            revision.editing_since = None
            revision.save(update_fields=["editing_user", "editing_since"])
        return Response({"released": True})

    @action(detail=True, methods=["get"], url_path="editing-status")
    def editing_status(self, request, pk=None):
        """Check who is currently editing."""
        revision = self.get_object()
        if revision.editing_user and revision.editing_since:
            elapsed = (timezone.now() - revision.editing_since).total_seconds()
            if elapsed < 600:
                return Response(
                    {
                        "editing": True,
                        "is_me": revision.editing_user == request.user,
                        "editing_user": {
                            "email": revision.editing_user.email,
                            "first_name": revision.editing_user.first_name,
                            "last_name": revision.editing_user.last_name,
                        },
                        "editing_since": revision.editing_since.isoformat(),
                    }
                )
        return Response({"editing": False})

    @action(detail=True, methods=["get"], url_path="edit-history")
    def edit_history(self, request, pk=None):
        """Return the edit history for this revision."""
        revision = self.get_object()
        edits = revision.edits.select_related("editor").all()
        data = [
            {
                "id": str(edit.id),
                "editor": {
                    "id": str(edit.editor.id),
                    "email": edit.editor.email,
                    "first_name": edit.editor.first_name,
                    "last_name": edit.editor.last_name,
                }
                if edit.editor
                else None,
                "summary": edit.summary,
                "created_at": edit.created_at.isoformat(),
            }
            for edit in edits
        ]
        return Response(data)

    @action(
        detail=True,
        methods=["get"],
        url_path="edit-snapshot/(?P<edit_id>[^/.]+)",
    )
    def edit_snapshot(self, request, pk=None, edit_id=None):
        """Return the content snapshot of a specific edit."""
        revision = self.get_object()
        try:
            edit = revision.edits.get(pk=edit_id)
        except DocumentEdit.DoesNotExist:
            return Response(
                {"error": "Edit not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(
            {
                "id": str(edit.id),
                "content": edit.content_snapshot,
                "summary": edit.summary,
                "created_at": edit.created_at.isoformat(),
                "editor": {
                    "email": edit.editor.email,
                    "first_name": edit.editor.first_name,
                    "last_name": edit.editor.last_name,
                }
                if edit.editor
                else None,
            }
        )

    @action(detail=True, methods=["post"], url_path="submit-for-review")
    def submit_for_review(self, request, pk=None):
        """Transition from draft or change_requested to in_review."""
        revision = self.get_object()
        if revision.status not in (
            DocumentRevision.Status.DRAFT,
            DocumentRevision.Status.CHANGE_REQUESTED,
        ):
            return Response(
                {
                    "error": "Only draft or change-requested revisions can be submitted for review."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        revision.status = DocumentRevision.Status.IN_REVIEW
        revision.save()
        _queue_review_notification(request, revision)
        return Response({"status": "in_review"})

    @action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        """The author takes an in-review revision back: in_review to draft."""
        revision = self.get_object()
        if revision.status != DocumentRevision.Status.IN_REVIEW:
            return Response(
                {"error": "Only in-review revisions can be withdrawn."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if revision.author_id and revision.author_id != request.user.id:
            return Response(
                {"error": "Only the author can withdraw this revision."},
                status=status.HTTP_403_FORBIDDEN,
            )
        revision.status = DocumentRevision.Status.DRAFT
        revision.save(update_fields=["status", "updated_at"])
        return Response({"status": "draft"})

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        """Approve a revision: transition from in_review to validated."""
        revision = self.get_object()
        if revision.status != DocumentRevision.Status.IN_REVIEW:
            return Response(
                {"error": "Only in-review revisions can be approved."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not revision.document.container.may_review(request.user):
            return _review_reserved()
        revision.validate(reviewer=request.user)
        _queue_review_notification(request, revision)
        return Response({"status": "validated"})

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        """Publish a validated revision: deprecate previous, generate PDF."""
        revision = self.get_object()
        if revision.status != DocumentRevision.Status.VALIDATED:
            return Response(
                {"error": "Only validated revisions can be published."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        revision.publish()
        _queue_review_notification(request, revision)

        # Uploaded revisions ARE the artifact (a file) — no markdown to snapshot.
        if revision.source == DocumentRevision.Source.AUTHORED:
            try:
                self._generate_pdf_snapshot(revision, request.user)
            except Exception as e:
                logger.warning("Failed to generate PDF snapshot", error=e)

        return Response({"status": "published"})

    @action(detail=True, methods=["post"], url_path="request-changes")
    def request_changes(self, request, pk=None):
        """Request changes on an in-review revision."""
        revision = self.get_object()
        if revision.status != DocumentRevision.Status.IN_REVIEW:
            return Response(
                {"error": "Only in-review revisions can have changes requested."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not revision.document.container.may_review(request.user):
            return _review_reserved()

        revision.mark_change_requested(
            reviewer=request.user,
            comments=request.data.get("reviewer_comments", ""),
        )
        _queue_review_notification(request, revision)
        return Response({"status": "change_requested"})

    @action(
        detail=True,
        methods=["get"],
        url_path="diff/(?P<other_id>[^/.]+)",
    )
    def diff(self, request, pk=None, other_id=None):
        """Compute unified diff between this revision and another of the same document."""
        revision = self.get_object()
        try:
            other = revision.document.revisions.get(pk=other_id)
        except DocumentRevision.DoesNotExist:
            return Response(
                {"error": "Other revision not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        diff_lines = list(
            difflib.unified_diff(
                other.content.splitlines(keepends=True),
                revision.content.splitlines(keepends=True),
                fromfile=f"v{other.version_number}",
                tofile=f"v{revision.version_number}",
            )
        )
        return Response({"diff": "".join(diff_lines)})

    @action(
        detail=True,
        methods=["get"],
        url_path="edit-diff/(?P<edit_a_id>[^/.]+)/(?P<edit_b_id>[^/.]+)",
    )
    def edit_diff(self, request, pk=None, edit_a_id=None, edit_b_id=None):
        """Compute unified diff between two DocumentEdit content snapshots."""
        revision = self.get_object()
        try:
            edit_a = revision.edits.select_related("editor").get(pk=edit_a_id)
        except DocumentEdit.DoesNotExist:
            return Response(
                {"error": "Edit A not found in this revision."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            edit_b = revision.edits.select_related("editor").get(pk=edit_b_id)
        except DocumentEdit.DoesNotExist:
            return Response(
                {"error": "Edit B not found in this revision."},
                status=status.HTTP_404_NOT_FOUND,
            )

        def _edit_info(edit):
            return {
                "id": str(edit.id),
                "editor": {
                    "email": edit.editor.email,
                    "first_name": edit.editor.first_name,
                    "last_name": edit.editor.last_name,
                }
                if edit.editor
                else None,
                "created_at": edit.created_at.isoformat(),
                "summary": edit.summary,
            }

        diff_lines = list(
            difflib.unified_diff(
                edit_a.content_snapshot.splitlines(keepends=True),
                edit_b.content_snapshot.splitlines(keepends=True),
                fromfile=f"Edit by {edit_a.editor.email if edit_a.editor else 'unknown'}",
                tofile=f"Edit by {edit_b.editor.email if edit_b.editor else 'unknown'}",
            )
        )
        return Response(
            {
                "diff": "".join(diff_lines),
                "from_edit": _edit_info(edit_a),
                "to_edit": _edit_info(edit_b),
            }
        )

    @staticmethod
    def _inline_images(html_content, accessible_ids):
        """Replace document attachment image URLs with base64 data URIs for PDF export."""
        import base64
        import re

        def replace_match(match):
            attachment_id = match.group(1)
            if UUID(attachment_id) not in accessible_ids:
                return match.group(0)
            try:
                attachment = DocumentAttachment.objects.get(pk=attachment_id)
                if attachment.file and attachment.file.storage.exists(
                    attachment.file.name
                ):
                    file_data = attachment.file.read()
                    content_type = (
                        mimetypes.guess_type(attachment.file.name)[0]
                        or "application/octet-stream"
                    )
                    b64 = base64.b64encode(file_data).decode("ascii")
                    return f'src="data:{content_type};base64,{b64}"'
            except DocumentAttachment.DoesNotExist:
                pass
            return match.group(0)

        # Match src attributes pointing to serve-image with a UUID attachment_id
        UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
        return re.sub(
            r'src="[^"]*[?&]_action=serve-image&amp;attachment_id=(' + UUID_RE + r')"',
            replace_match,
            html_content,
        )

    @action(detail=True, methods=["get"], url_path="export-pdf")
    def export_pdf(self, request, pk=None):
        """Export revision content as a PDF document."""
        revision = self.get_object()
        pdf = self._render_pdf_bytes(revision, request.user)
        response = HttpResponse(pdf, content_type="application/pdf")
        filename = slugify(revision.document.display_name)
        response["Content-Disposition"] = (
            f'attachment; filename="{filename}_v{revision.version_number}.pdf"'
        )
        return response

    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(DocumentRevision.Status.choices))

    def _render_pdf_bytes(self, revision, user):
        """Render a revision to PDF bytes (shared by export and snapshot)."""
        import markdown as md_lib
        from django.utils.safestring import mark_safe

        content_html = md_lib.markdown(
            revision.content,
            extensions=["tables", "fenced_code", "toc", "nl2br"],
        )
        content_html = _render_mermaid_blocks(content_html)
        accessible_ids = readable_ids(user, DocumentAttachment)

        content_html = mark_safe(self._inline_images(content_html, accessible_ids))

        author_name = str(revision.author) if revision.author else ""
        reviewer_name = (
            str(revision.reviewer)
            if revision.reviewer
            and revision.status in DocumentRevision.APPROVED_STATUSES
            else ""
        )
        doc = revision.document
        container = getattr(doc, "container", None)
        document_type_label = ""
        if container:
            document_type_label = dict(container.DocumentType.choices).get(
                container.document_type, container.document_type
            )
        logo_base64, logo_mime_type = self._client_logo()
        cls = getattr(container, "classification", None) if container else None
        classification = (
            {
                "abbreviation": cls.abbreviation,
                "name": cls.name,
                "hexcolor": cls.hexcolor or "#000000",
                "scheme": cls.object_classification.ref_id
                or cls.object_classification.name,
            }
            if cls
            else None
        )
        # Both dates are local days in the report time zone, like the other reports.
        tz = get_report_timezone()
        context = {
            "policy_name": doc.display_name,
            "classification": classification,
            "version_number": revision.version_number,
            "status": revision.status,
            "status_display": revision.get_status_display(),
            "author_name": author_name,
            "reviewer_name": reviewer_name,
            "published_at": (
                revision.published_at.astimezone(tz).strftime("%Y-%m-%d")
                if revision.published_at
                else ""
            ),
            "date": timezone.now().astimezone(tz).strftime("%Y-%m-%d"),
            "content_html": content_html,
            # Aliases exposed to custom override templates (DOC_HTML_TEMPLATE_REGISTRY).
            "title": doc.display_name,
            "content": content_html,
            "version": revision.version_number,
            "document_type": document_type_label,
            "logo_base64": logo_base64,
            "logo_mime_type": logo_mime_type,
        }
        html_string = self._resolve_document_html(revision, context)

        return HTML(string=html_string, url_fetcher=_safe_url_fetcher).write_pdf()

    def _client_logo(self):
        """Return (base64, mime_type) of the org logo, or ('', '') in the
        community edition where ClientSettings is not installed."""
        try:
            from enterprise_core.models import ClientSettings
        except Exception:
            return "", ""
        cs = ClientSettings.objects.first()
        if not cs or not cs.logo:
            return "", ""
        return cs.logo_base64 or "", cs.logo_mime_type or ""

    def _resolve_document_html(self, revision, context):
        """Render the document PDF HTML, preferring an active per-language
        custom override (enterprise) over the built-in template."""
        from core.models import CustomDocHtmlTemplate
        from django.template import Template, Context
        from .html_templates import find_forbidden_template_tags

        locale = getattr(revision.document, "locale", None) or "en"
        override = (
            CustomDocHtmlTemplate.objects.filter(
                template_key="document_pdf", language=locale, is_active=True
            )
            .exclude(file="")
            .first()
        )
        if override and override.file:
            try:
                with override.file.open("rb") as fh:
                    template_source = fh.read().decode("utf-8")
                forbidden = find_forbidden_template_tags(template_source)
                if forbidden:
                    logger.warning(
                        "Custom document template uses forbidden tags, falling back",
                        tags=forbidden,
                    )
                else:
                    return Template(template_source).render(Context(context))
            except Exception as e:
                logger.warning(
                    "Failed to render custom document template, falling back to default",
                    error=e,
                )
        return render_to_string("doc_management/policy_document_pdf.html", context)

    def _generate_pdf_snapshot(self, revision, user):
        """Generate and save a PDF snapshot for a revision."""
        from django.core.files.base import ContentFile

        pdf_content = self._render_pdf_bytes(revision, user)
        filename = slugify(revision.document.display_name)
        revision.pdf_snapshot.save(
            f"{filename}_v{revision.version_number}.pdf",
            ContentFile(pdf_content),
            save=True,
        )
