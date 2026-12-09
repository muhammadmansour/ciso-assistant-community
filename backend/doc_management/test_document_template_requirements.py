"""A document template lists the requirements whose evidence follows it; its
headings are the 4th source of the "What this document should cover" prompt."""

import pytest

from core.models import Framework, RequirementNode
from doc_management import coverage_prompt as cp
from doc_management.models import DocumentTemplate
from iam.models import Folder

CONTENT = """# Chair appointment

## Purpose
Why the committee needs a senior chair

## Appointment
- The decision appointing the chair
"""


@pytest.fixture
def requirement(db):
    root = Folder.objects.get_or_create(
        content_type=Folder.ContentType.ROOT, defaults={"name": "Global"}
    )[0]
    fw = Framework.objects.create(name="fw", folder=root)
    return RequirementNode.objects.create(
        urn="urn:test:fw:r1", ref_id="R1", name="Req", framework=fw, assessable=True,
        folder=root,
    )


def _template(requirement, locale="en", ref="chair"):
    t = DocumentTemplate.objects.create(
        ref_id=ref, locale=locale, name=f"Chair ({locale})", content=CONTENT,
        document_type="procedure", folder=Folder.get_root_folder(),
    )
    t.requirements.add(requirement)
    return t


def test_requirement_reaches_its_templates(requirement):
    t = _template(requirement)
    assert list(requirement.document_templates.all()) == [t]


def test_outline_reads_headings_and_first_line():
    assert cp.template_outline(CONTENT) == [
        {"title": "Chair appointment", "description": ""},
        {"title": "Purpose", "description": "Why the committee needs a senior chair"},
        {"title": "Appointment", "description": "The decision appointing the chair"},
    ]


def test_sources_use_the_english_template(requirement):
    _template(requirement, locale="ar", ref="chair")
    _template(requirement, locale="en", ref="chair")
    sources = cp.requirement_sources(requirement)
    assert sources["template_name"] == "Chair (en)"
    assert {"title": "Purpose", "description": "Why the committee needs a senior chair"} in sources["template"]


def test_no_template_means_no_fourth_source(requirement):
    assert cp.requirement_sources(requirement)["template"] == []
