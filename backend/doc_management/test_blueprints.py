"""Drafting configs (read from YAML, no tables) and the draft context saved
with a drafted document: its requirements and "What this document should cover"."""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import ComplianceAssessment, Framework, Perimeter, RequirementNode
from core.startup import startup
from doc_management import blueprints
from doc_management.blueprints import load_files
from doc_management.models import CoverageItem, DocumentContainer, DocumentDraftContext
from iam.models import Folder, User, UserGroup, UserGroupCodename

BASE = "/api/document-containers"


def _client(user):
    c = APIClient()
    _, token = AuthToken.objects.create(user=user)
    c.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return c


@pytest.fixture
def setup(db):
    startup(sender=None)
    domain = Folder.objects.create(
        name="Drafts", parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )
    Folder.create_default_ug_and_ra(domain)
    fw = Framework.objects.create(name="fw", folder=domain)
    RequirementNode.objects.create(
        urn="urn:test:fw:r1", ref_id="R1", name="Chair", framework=fw,
        assessable=True, folder=domain,
    )
    audit = ComplianceAssessment.objects.create(
        name="A", framework=fw, perimeter=Perimeter.objects.create(name="P", folder=domain)
    )
    audit.create_requirement_assessments()
    container = DocumentContainer.objects.create(name="Chair evidence", folder=domain)

    admin = User.objects.create_user("admin@bp.test")
    admin.user_groups.add(
        UserGroup.objects.get(name="BI-UG-ADM", folder=Folder.get_root_folder())
    )
    reader = User.objects.create_user("reader@bp.test")
    reader.user_groups.add(
        UserGroup.objects.get(name=str(UserGroupCodename.READER), folder=domain)
    )
    return {
        "audit": audit,
        "ra": audit.requirement_assessments.get(),
        "container": container,
        "admin": _client(admin),
        "reader": _client(reader),
    }


class TestConfigs:
    def test_one_config_per_document_type_plus_evidence(self):
        keys = {f["key"] for f in load_files()}
        assert keys == {"evidence", *DocumentContainer.DocumentType.values}

    def test_evidence_keeps_outline_and_ai_checklist(self):
        evidence = blueprints.get("evidence")
        assert len(evidence["sections"]) == 9
        assert [p["kind"] for p in evidence["panels"]] == ["outline", "coverage_checklist"]

    def test_other_types_have_predefined_items_in_both_languages(self):
        for t in DocumentContainer.DocumentType.values:
            panels = {p["kind"]: p for p in blueprints.get(t)["panels"]}
            assert set(panels) == {"outline", "checklist"}, t
            items = panels["checklist"]["items"]
            assert items and all(i["text"]["en"] and i["text"]["ar"] for i in items), t


class TestBlueprintApi:
    def test_returns_sections_and_panels_in_both_languages(self, setup):
        res = setup["reader"].get(f"{BASE}/blueprints/evidence/")
        assert res.status_code == 200
        data = res.json()
        assert data["document_type"] == "procedure"
        purpose = data["sections"][0]
        assert purpose["key"] == "purpose"
        assert purpose["title"] == {"en": "Purpose", "ar": "الغرض"}
        kinds = [s["kind"] for s in data["sections"]]
        assert "coverage_items" in kinds and "requirements" in kinds
        coverage = data["panels"][1]
        assert coverage["kind"] == "coverage_checklist"
        assert coverage["generator"] == "ai"

    def test_lists_every_config(self, setup):
        res = setup["reader"].get(f"{BASE}/blueprints/")
        assert res.status_code == 200
        assert [c["key"] for c in res.json()][0] == "evidence"

    def test_unknown_blueprint(self, setup):
        assert setup["reader"].get(f"{BASE}/blueprints/nope/").status_code == 404


class TestDraftContext:
    def _post(self, setup, client="admin", **extra):
        body = {
            "blueprint": "evidence",
            "requirement_assessments": [str(setup["ra"].id)],
            "coverage_items": [
                {"refId": "R1", "text": "Chair is from top management", "source": "description",
                 "status": "covered", "generated_by": "ai"},
                {"refId": "R1", "text": "Appointment decision", "source": "bogus"},
                {"refId": "R1", "text": "  "},
            ],
        }
        body.update(extra)
        return setup[client].post(
            f"{BASE}/{setup['container'].id}/draft-context/", body, format="json"
        )

    def test_saves_context_and_checklist(self, setup):
        res = self._post(setup)
        assert res.status_code == 200, res.content
        data = res.json()
        assert data["blueprint"] == "evidence"
        assert data["requirement_assessments"] == [str(setup["ra"].id)]
        assert [i["text"] for i in data["coverage_items"]] == [
            "Chair is from top management",
            "Appointment decision",
        ]
        first, second = data["coverage_items"]
        assert first["status"] == "covered" and first["generated_by"] == "ai"
        assert first["refId"] == "R1"
        assert second["source"] == "description" and second["status"] == "open"
        ctx = DocumentDraftContext.objects.get(container=setup["container"])
        assert setup["audit"] in ctx.compliance_assessments.all()
        assert setup["ra"].drafted_documents.get() == ctx

    def test_post_replaces_the_checklist(self, setup):
        self._post(setup)
        self._post(setup, coverage_items=[{"refId": "R1", "text": "Only this"}])
        assert list(CoverageItem.objects.values_list("text", flat=True)) == ["Only this"]

    def test_get_reads_it_back(self, setup):
        self._post(setup)
        res = setup["reader"].get(f"{BASE}/{setup['container'].id}/draft-context/")
        assert res.status_code == 200
        assert len(res.json()["coverage_items"]) == 2

    def test_unknown_config_is_not_kept(self, setup):
        res = self._post(setup, blueprint="nope")
        assert res.json()["blueprint"] is None

    def test_reader_cannot_change_it(self, setup):
        assert self._post(setup, client="reader").status_code == 403
