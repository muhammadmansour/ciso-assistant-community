"""Library uploads (index) and "Insert as" (table, chart, brief, summary), with
the model mocked."""

import io
import json
from unittest.mock import MagicMock, patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from doc_management import assist

SOURCE = {
    "kind": "upload",
    "name": "Risk Appetite Statement.pdf",
    "text": "[page 4]\nHigh 15-25: risk committee. Medium 8-14: senior management.",
}


def _llm(reply):
    llm = MagicMock()
    llm.generate.return_value = reply
    return patch.object(assist, "get_llm_strict", return_value=llm), llm


class TestIndex:
    def test_text_file(self):
        out = assist.index_file(SimpleUploadedFile("notes.md", "# Risk levels\nHigh".encode()))
        assert out == {"text": "# Risk levels\nHigh", "pages": 0, "chars": 18}

    def test_docx_paragraphs_and_tables(self):
        import docx

        document = docx.Document()
        document.add_paragraph("Risk appetite")
        table = document.add_table(rows=1, cols=2)
        table.rows[0].cells[0].text = "High"
        table.rows[0].cells[1].text = "Committee"
        buffer = io.BytesIO()
        document.save(buffer)
        out = assist.index_file(SimpleUploadedFile("appetite.docx", buffer.getvalue()))
        assert out["text"] == "Risk appetite\nHigh | Committee"

    def test_refuses_unknown_and_empty_files(self):
        with pytest.raises(assist.AssistInputError):
            assist.index_file(SimpleUploadedFile("image.png", b"\x89PNG"))
        with pytest.raises(assist.AssistInputError):
            assist.index_file(SimpleUploadedFile("empty.txt", b""))
        with pytest.raises(assist.AssistInputError):
            assist.index_file(SimpleUploadedFile("broken.pdf", b"not a pdf"))


class TestInsert:
    def test_request_names_section_format_and_language(self):
        req = assist.insert_request(SOURCE, "table", "Risk levels and acceptance authority", {}, "ar")
        assert "SECTION: Risk levels and acceptance authority" in req["context"]
        assert "[page 4]" in req["context"]
        assert "Markdown table" in req["system_prompt"]
        assert "in Arabic" in req["system_prompt"]

    def test_unknown_format_is_refused(self):
        with pytest.raises(assist.AssistInputError):
            assist.insert_request(SOURCE, "poem", "", {}, "en")

    def test_table_comes_back_with_its_citation(self):
        patcher, _ = _llm(json.dumps({"markdown": "| Level | Owner |\n| --- | --- |", "citation": "page 4"}))
        with patcher:
            out = assist.insert(SOURCE, "table", "Risk levels")
        assert out == {"markdown": "| Level | Owner |\n| --- | --- |", "citation": "page 4", "chart": None}

    def test_chart_keeps_matching_labels_and_values(self):
        patcher, _ = _llm(
            json.dumps(
                {
                    "markdown": "Score range per level.",
                    "citation": "",
                    "chart": {"title": "Levels", "unit": "", "labels": ["High", "Medium", "Low"], "values": [25, "14"]},
                }
            )
        )
        with patcher:
            out = assist.insert(SOURCE, "chart", "Risk levels")
        assert out["chart"] == {"title": "Levels", "unit": "", "labels": ["High", "Medium"], "values": [25.0, 14.0]}

    def test_empty_answer_is_an_error(self):
        patcher, _ = _llm(json.dumps({"markdown": "", "citation": ""}))
        with patcher, pytest.raises(assist.AssistInputError):
            assist.insert(SOURCE, "brief", "Risk levels")


URL = "/api/document-containers/assist/"


@pytest.fixture
def editor(db):
    from knox.models import AuthToken
    from rest_framework.test import APIClient

    from core.startup import startup
    from iam.models import Folder, User, UserGroup

    startup(sender=None)
    domain = Folder.objects.create(
        name="Insert", parent_folder=Folder.get_root_folder(), content_type=Folder.ContentType.DOMAIN
    )
    Folder.create_default_ug_and_ra(domain)
    user = User.objects.create_user("insert@assist.test")
    user.user_groups.add(UserGroup.objects.get(name="BI-UG-ADM", folder=Folder.get_root_folder()))
    client = APIClient()
    _, token = AuthToken.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return client, str(domain.id)


def test_endpoint_indexes_an_upload(editor):
    client, folder = editor
    res = client.post(
        URL,
        {"folder": folder, "mode": "index", "file": SimpleUploadedFile("a.txt", b"Risk levels")},
        format="multipart",
    )
    assert res.status_code == 200, res.content
    assert res.json()["text"] == "Risk levels"


def test_endpoint_inserts(editor):
    client, folder = editor
    patcher, _ = _llm(json.dumps({"markdown": "- High: committee", "citation": "page 4"}))
    with patcher:
        res = client.post(
            URL,
            {"folder": folder, "mode": "insert", "format": "summary", "source": SOURCE, "section": "Risk levels"},
            format="json",
        )
    assert res.status_code == 200, res.content
    assert res.json()["markdown"] == "- High: committee"


class TestArabicPdfText:
    def test_glyph_forms_and_visual_order_become_readable(self):
        # As pypdf returns an Arabic PDF line: glyph forms, words right to left.
        raw = "اﻟﻣﺻدرة اﻟﺟﮭﺔ[اﻟﺗﻌﯾﯾن ﻟﻘرار اﻟﻣﺻدرة اﻟﺟﮭﺔ]\n:اﻟﺟﮭﺔ ﻓﻲ\nPage 1 of 1"
        assert assist.fix_rtl_pdf_text(raw).split("\n") == [
            "[الجهة المصدرة لقرار التعيين] الجهة المصدرة",
            "في الجهة:",
            "Page 1 of 1",
        ]

    def test_blank_form_fields_are_never_facts(self):
        for prompt in (
            assist.CHAT_SYSTEM_PROMPT,
            assist.draft_request({}, [{"title": "Scope", "sources": []}], "ar")["system_prompt"],
            assist.insert_request(
                {"kind": "upload", "name": "a.pdf", "text": "[date]"}, "brief", "", {}, "en"
            )["system_prompt"],
        ):
            assert "blank form" in prompt
            assert assist.NO_SOURCE_NAMES_RULE in prompt


def _pdf(pages: list[str]) -> bytes:
    """A minimal PDF with one line of Helvetica text per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content = len(objects)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


def test_endpoint_indexes_a_pdf_page_by_page(editor):
    client, folder = editor
    pdf = _pdf(["Risk levels: High, Medium, Low", "The committee meets quarterly"])
    res = client.post(
        URL,
        {"folder": folder, "mode": "index", "file": SimpleUploadedFile("policy.pdf", pdf, "application/pdf")},
        format="multipart",
    )
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["pages"] == 2
    assert body["text"].startswith("[page 1]\nRisk levels: High, Medium, Low")
    assert "[page 2]\nThe committee meets quarterly" in body["text"]


def test_endpoint_refuses_a_file_it_cannot_read(editor):
    client, folder = editor
    res = client.post(
        URL,
        {"folder": folder, "mode": "index", "file": SimpleUploadedFile("photo.png", b"\x89PNG")},
        format="multipart",
    )
    assert res.status_code == 400
    assert res.json()["error"]


class TestOldUploadText:
    def test_glyph_forms_are_repaired_and_readable_text_left_alone(self):
        from doc_management.assistant_sessions import readable_text

        garbled = "اﻟﺗﻌﯾﯾن ﻗرار ﺗﻔﺎﺻﯾل"
        assert readable_text(garbled) == "تفاصيل قرار التعيين"
        readable = "تفاصيل قرار التعيين"
        assert readable_text(readable) == readable
        assert readable_text("[page 1]\nRisk levels") == "[page 1]\nRisk levels"
