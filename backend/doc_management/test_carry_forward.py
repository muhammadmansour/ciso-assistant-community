"""Carrying last cycle's evidence forward: scopes, the proposed mapping, the
run that copies or links evidence, and the AI re-check (model mocked)."""

import json
from unittest.mock import MagicMock, patch

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    EvidenceRevision,
    Framework,
    Perimeter,
    RequirementAssessment,
    RequirementNode,
)
from core.startup import startup
from doc_management import carry_forward
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, User, UserGroup, UserGroupCodename

BASE = "/api/document-containers/carry-forward"


def _client(user):
    client = APIClient()
    _, token = AuthToken.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return client


def _framework(name, folder, reqs):
    fw = Framework.objects.create(name=name, folder=folder)
    root = f"urn:test:{name}"
    RequirementNode.objects.create(
        urn=f"{root}:gov", ref_id="GOV", name="Governance", framework=fw,
        assessable=False, folder=folder,
    )
    RequirementNode.objects.create(
        urn=f"{root}:ops", ref_id="OPS", name="Operations", framework=fw,
        assessable=False, folder=folder,
    )
    for i, (section, ref, desc) in enumerate(reqs):
        RequirementNode.objects.create(
            urn=f"{root}:{ref.lower()}", ref_id=ref, name=f"Req {ref}",
            description=desc, framework=fw, assessable=True,
            parent_urn=f"{root}:{section}", order_id=i, folder=folder,
        )
    return fw


def _audit(name, fw, perimeter, status="in_progress"):
    audit = ComplianceAssessment.objects.create(
        name=name, framework=fw, perimeter=perimeter, status=status
    )
    audit.create_requirement_assessments()
    return audit


def _ra(audit, ref):
    return RequirementAssessment.objects.get(
        compliance_assessment=audit, requirement__ref_id=ref
    )


@pytest.fixture
def setup(db):
    startup(sender=None)
    domain = Folder.objects.create(
        name="Cycles",
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )
    Folder.create_default_ug_and_ra(domain)
    perimeter = Perimeter.objects.create(name="Org", folder=domain)
    reqs = [
        ("gov", "GOV.1", "Have an ethics policy"),
        ("gov", "GOV.2", "Have a committee charter"),
        ("gov", "GOV.3", "Keep a model inventory"),
        ("ops", "OPS.1", "Run backups"),
    ]
    fw = _framework("fw25", domain, reqs)
    last = _audit("Assessment 2025", fw, perimeter, status="done")
    this = _audit("Assessment 2026", fw, perimeter)

    # GOV.1: an approved evidence file.
    ev = Evidence.objects.create(
        name="AI ethics policy", folder=domain, status=Evidence.Status.APPROVED
    )
    EvidenceRevision.objects.create(evidence=ev, version=1, link="https://example.org/p")
    _ra(last, "GOV.1").evidences.add(ev)

    # GOV.2: a published document linked through an applied control.
    control = AppliedControl.objects.create(name="Committee", folder=domain)
    _ra(last, "GOV.2").applied_controls.add(control)
    container = DocumentContainer.objects.create(name="AI committee charter", folder=domain)
    container.applied_controls.add(control)
    doc = ManagedDocument.objects.create(container=container, locale="en", default_locale=True)
    rev = DocumentRevision.objects.create(document=doc, content="# Charter")
    rev.publish()
    doc.current_revision = rev
    doc.save()

    # GOV.3: evidence that was only a draft, and the requirement was not met.
    draft = Evidence.objects.create(name="Model inventory", folder=domain)
    ra3 = _ra(last, "GOV.3")
    ra3.evidences.add(draft)
    ra3.result = "partially_compliant"
    ra3.save()

    admin = User.objects.create_user("admin@carry.test")
    admin.user_groups.add(
        UserGroup.objects.get(name="BI-UG-ADM", folder=Folder.get_root_folder())
    )
    reader = User.objects.create_user("reader@carry.test")
    reader.user_groups.add(
        UserGroup.objects.get(name=str(UserGroupCodename.READER), folder=domain)
    )
    return {
        "domain": domain,
        "last": last,
        "this": this,
        "fw": fw,
        "evidence": ev,
        "container": container,
        "control": control,
        "admin": _client(admin),
        "reader": _client(reader),
        "outsider": _client(User.objects.create_user("out@carry.test")),
    }


def _rows_by_ref(data):
    return {r["destination_ref"]: r for r in data["rows"]}


class TestScopes:
    def test_lists_sections_with_counts(self, setup):
        res = setup["admin"].get(
            f"{BASE}/scopes/", {"compliance_assessment": setup["last"].id}
        )
        assert res.status_code == 200
        scopes = {s["ref_id"]: s for s in res.json()["scopes"]}
        assert scopes["GOV"]["total"] == 3
        assert scopes["GOV"]["with_evidence"] == 2
        assert scopes["OPS"]["total"] == 1

    def test_hidden_audit_is_not_found(self, setup):
        res = setup["outsider"].get(
            f"{BASE}/scopes/", {"compliance_assessment": setup["last"].id}
        )
        assert res.status_code == 404


class TestPlan:
    def _plan(self, setup, **extra):
        body = {"source": str(setup["last"].id), "destination": str(setup["this"].id)}
        body.update(extra)
        return setup["admin"].post(f"{BASE}/plan/", body, format="json")

    def test_proposes_actions_per_requirement(self, setup):
        res = self._plan(setup)
        assert res.status_code == 200
        data = res.json()
        assert data["same_framework"] is True
        rows = _rows_by_ref(data)
        assert rows["GOV.1"]["match"] == "same_code"
        assert rows["GOV.1"]["action"] == "duplicate"
        assert rows["GOV.1"]["items"][0]["name"] == "AI ethics policy"
        assert rows["GOV.2"]["items"][0]["kind"] == "document"
        # Only a draft existed: held back as not approved, nothing to carry.
        assert rows["GOV.3"]["match"] == "no_source"
        assert rows["GOV.3"]["held_back"] == 1
        assert rows["OPS.1"]["action"] == "draft_new"

    def test_weak_result_needs_a_look_when_drafts_are_included(self, setup):
        rows = _rows_by_ref(self._plan(setup, approved_only=False).json())
        assert rows["GOV.3"]["match"] == "needs_look"
        assert "weak_result" in rows["GOV.3"]["reasons"]
        assert rows["GOV.3"]["action"] == "load_library"

    def test_scope_narrows_rows(self, setup):
        urn = "urn:test:fw25:gov"
        rows = _rows_by_ref(
            self._plan(setup, source_scope=urn, destination_scope=urn).json()
        )
        assert set(rows) == {"GOV.1", "GOV.2", "GOV.3"}

    def test_take_documents_only(self, setup):
        rows = _rows_by_ref(self._plan(setup, take="documents").json())
        assert rows["GOV.1"]["items"] == []
        assert rows["GOV.2"]["items"]

    def test_different_edition_matches_by_code_and_flags_changed_text(self, setup):
        fw26 = _framework(
            "fw26",
            setup["domain"],
            [("gov", "GOV.1", "Have an ethics policy reviewed by the board")],
        )
        new = _audit("Assessment 2026 b", fw26, Perimeter.objects.get(name="Org"))
        res = setup["admin"].post(
            f"{BASE}/plan/",
            {"source": str(setup["last"].id), "destination": str(new.id)},
            format="json",
        )
        data = res.json()
        assert data["same_framework"] is False
        row = _rows_by_ref(data)["GOV.1"]
        assert row["match"] == "needs_look"
        assert "text_changed" in row["reasons"]

    def test_started_from_one_control(self, setup):
        _ra(setup["this"], "GOV.2").applied_controls.add(setup["control"])
        rows = _rows_by_ref(
            self._plan(setup, applied_control=str(setup["control"].id)).json()
        )
        assert set(rows) == {"GOV.2"}

    def test_started_from_one_requirement(self, setup):
        ra = _ra(setup["this"], "OPS.1")
        rows = _rows_by_ref(self._plan(setup, requirement_assessment=str(ra.id)).json())
        assert set(rows) == {"OPS.1"}

    def test_same_audit_is_refused(self, setup):
        res = setup["admin"].post(
            f"{BASE}/plan/",
            {"source": str(setup["last"].id), "destination": str(setup["last"].id)},
            format="json",
        )
        assert res.status_code == 400


class TestRun:
    def _rows(self, setup):
        res = setup["admin"].post(
            f"{BASE}/plan/",
            {"source": str(setup["last"].id), "destination": str(setup["this"].id)},
            format="json",
        )
        return res.json()["rows"]

    def test_duplicates_as_drafts(self, setup):
        rows = self._rows(setup)
        res = setup["admin"].post(
            f"{BASE}/run/",
            {
                "destination": str(setup["this"].id),
                "rows": rows,
                "create_as": "drafts",
                "year_label": "2026",
            },
            format="json",
        )
        assert res.status_code == 200, res.content
        gov1 = _ra(setup["this"], "GOV.1")
        copy = gov1.evidences.get()
        assert copy.id != setup["evidence"].id
        assert copy.name == "AI ethics policy (2026)"
        assert copy.status == Evidence.Status.DRAFT
        assert copy.revisions.get().link == "https://example.org/p"

        new_doc = DocumentContainer.objects.get(name="AI committee charter (2026)")
        assert setup["control"] in new_doc.applied_controls.all()
        doc = new_doc.documents.get()
        assert doc.current_revision.content == "# Charter"
        assert doc.current_revision.status == DocumentRevision.Status.DRAFT
        # The source is untouched.
        assert setup["evidence"].status == Evidence.Status.APPROVED

    def test_links_instead_of_copies(self, setup):
        rows = self._rows(setup)
        res = setup["admin"].post(
            f"{BASE}/run/",
            {"destination": str(setup["this"].id), "rows": rows, "create_as": "links"},
            format="json",
        )
        assert res.status_code == 200
        assert _ra(setup["this"], "GOV.1").evidences.get() == setup["evidence"]
        assert Evidence.objects.count() == 2

    def test_only_duplicate_rows_change_anything(self, setup):
        rows = self._rows(setup)
        for r in rows:
            r["action"] = "skip"
        setup["admin"].post(
            f"{BASE}/run/",
            {"destination": str(setup["this"].id), "rows": rows, "create_as": "drafts"},
            format="json",
        )
        assert not _ra(setup["this"], "GOV.1").evidences.exists()

    def test_row_from_another_audit_is_refused(self, setup):
        rows = self._rows(setup)
        rows[0]["destination_ra"] = str(_ra(setup["last"], "GOV.1").id)
        res = setup["admin"].post(
            f"{BASE}/run/",
            {"destination": str(setup["this"].id), "rows": rows, "create_as": "drafts"},
            format="json",
        )
        assert res.status_code == 400
        assert not _ra(setup["this"], "GOV.2").evidences.exists()

    def test_reader_cannot_run(self, setup):
        rows = self._rows(setup)
        res = setup["reader"].post(
            f"{BASE}/run/",
            {"destination": str(setup["this"].id), "rows": rows, "create_as": "drafts"},
            format="json",
        )
        assert res.status_code == 403


class TestRecheck:
    def test_keeps_only_valid_suggestions(self, setup):
        rows = [
            {"destination_ra": "a", "destination_ref": "GOV.1", "action": "duplicate"},
            {"destination_ra": "b", "destination_ref": "GOV.2", "action": "duplicate"},
        ]
        llm = MagicMock()
        llm.generate.return_value = json.dumps(
            {
                "suggestions": [
                    {"destination_ra": "a", "action": "draft_new", "reason": "New ask"},
                    {"destination_ra": "zzz", "action": "skip", "reason": "x"},
                    {"destination_ra": "b", "action": "explode", "reason": "x"},
                ]
            }
        )
        with patch(
            "automation.workflows.ai_provider.get_llm_strict", return_value=llm
        ):
            out = carry_forward.recheck(
                rows, [{"name": "What changed", "text": "GOV.1 now needs a board review"}]
            )
        assert out == [{"destination_ra": "a", "action": "draft_new", "reason": "New ask"}]
        assert "GOV.1 now needs a board review" in llm.generate.call_args.kwargs["context"]

    def test_needs_documents(self, setup):
        with pytest.raises(carry_forward.CarryForwardError):
            carry_forward.recheck([{"destination_ra": "a"}], [])
