"""Incident import: the relation columns (owners, threats, assets,
qualifications, entities, risk_scenarios) link existing records."""

from unittest.mock import patch

import pytest

from core.models import (
    Actor,
    Asset,
    Incident,
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    TaskTemplate,
    Team,
    Terminology,
    Threat,
)
from data_wizard.views import BaseContext, ConflictMode, IncidentRecordConsumer
from iam.models import Folder, User
from tprm.models import Entity

from .test_templates import _post_template


def _all_viewable(user, model, *args, **kwargs):
    return list(model.objects.values_list("id", flat=True))


@pytest.fixture(autouse=True)
def everything_viewable():
    with patch(
        "data_wizard.views.RoleAssignment.get_viewable_object_ids",
        side_effect=_all_viewable,
    ):
        yield


@pytest.fixture
def may_create():
    """Whether the importer may add the missing objects; True unless a test
    sets it."""
    allowed = {"value": True}
    with patch(
        "data_wizard.views.may_import",
        side_effect=lambda *a, **k: allowed["value"],
    ):
        yield allowed


@pytest.fixture
def linked(domain_folder, other_folder, root_folder):
    """One of each linkable object, mostly in the import's domain."""
    matrix = RiskMatrix.objects.create(
        name="m", folder=root_folder, json_definition={"probability": [], "impact": []}
    )
    perimeter = Perimeter.objects.create(name="p", folder=domain_folder)
    assessment = RiskAssessment.objects.create(
        name="ra", perimeter=perimeter, risk_matrix=matrix, folder=domain_folder
    )
    owner = User.objects.create_user(email="owner@links.test")
    qualification, _ = Terminology.objects.get_or_create(
        name="confidentiality",
        field_path=Terminology.FieldPath.QUALIFICATIONS,
        defaults={"folder": root_folder, "is_visible": True},
    )
    return {
        "owner": owner,
        "threat": Threat.objects.create(
            name="Ransomware", ref_id="T.01", folder=root_folder
        ),
        "asset": Asset.objects.create(name="Core DB", folder=domain_folder),
        "asset_other": Asset.objects.create(name="Core DB", folder=other_folder),
        "entity": Entity.objects.create(name="Acme Hosting", folder=root_folder),
        "scenario": RiskScenario.objects.create(
            name="Ransomware encrypts payments", ref_id="R.1", risk_assessment=assessment
        ),
        "qualification": qualification,
    }


def _context(admin_user, domain_folder, mode=ConflictMode.STOP):
    from unittest.mock import MagicMock

    request = MagicMock()
    request.user = admin_user
    return BaseContext(
        request=request,
        folder_id=str(domain_folder.id),
        folders_map={},
        on_conflict=mode,
    )


def _import(admin_user, domain_folder, records, mode=ConflictMode.STOP):
    return IncidentRecordConsumer(
        _context(admin_user, domain_folder, mode)
    ).process_records(records)


@pytest.mark.django_db
class TestIncidentLinkColumns:
    def test_links_every_column(self, admin_user, domain_folder, linked):
        result = _import(
            admin_user,
            domain_folder,
            [
                {
                    "name": "Outage",
                    "owners": "owner@links.test",
                    "threats": "T.01",
                    "assets": "core db",
                    "qualifications": "Confidentiality",
                    "entities": "Acme Hosting",
                    "risk scenarios": "R.1",
                }
            ],
        )
        assert result.created == 1, result.to_dict()
        assert not result.warnings
        incident = Incident.objects.get(name="Outage")
        assert list(incident.owners.all()) == [Actor.objects.get(user=linked["owner"])]
        assert list(incident.threats.all()) == [linked["threat"]]
        # The domain's own asset wins over the same name elsewhere.
        assert list(incident.assets.all()) == [linked["asset"]]
        assert list(incident.qualifications.all()) == [linked["qualification"]]
        assert list(incident.entities.all()) == [linked["entity"]]
        assert list(incident.risk_scenarios.all()) == [linked["scenario"]]

    def test_unknown_names_warn_and_keep_the_row(
        self, admin_user, domain_folder, linked, may_create
    ):
        may_create["value"] = False
        result = _import(
            admin_user,
            domain_folder,
            [{"name": "Outage", "assets": "Core DB|Nope", "threats": "Ghost"}],
        )
        assert result.created == 1
        assert len(result.warnings) == 1
        message = result.warnings[0].error
        assert "Could not resolve assets: Nope" in message
        assert "Could not resolve threats: Ghost" in message
        incident = Incident.objects.get(name="Outage")
        assert list(incident.assets.all()) == [linked["asset"]]
        assert not incident.threats.exists()
        # Without the right to add them, nothing is created.
        assert not Asset.objects.filter(name="Nope").exists()
        assert not Threat.objects.filter(name="Ghost").exists()

    def test_same_name_twice_elsewhere_is_ambiguous(
        self, admin_user, domain_folder, other_folder, root_folder, linked
    ):
        Entity.objects.create(name="Twin", folder=other_folder)
        Entity.objects.create(name="Twin", folder=root_folder)
        result = _import(
            admin_user, domain_folder, [{"name": "Outage", "entities": "Twin"}]
        )
        assert result.created == 1
        assert "Several entities match Twin" in result.warnings[0].error
        assert not Incident.objects.get(name="Outage").entities.exists()

    def test_update_replaces_present_columns_and_keeps_absent_ones(
        self, admin_user, domain_folder, linked
    ):
        _import(
            admin_user,
            domain_folder,
            [{"name": "Outage", "assets": "Core DB", "threats": "Ransomware"}],
        )
        result = _import(
            admin_user,
            domain_folder,
            [{"name": "Outage", "assets": "", "entities": "Acme Hosting"}],
            mode=ConflictMode.UPDATE,
        )
        assert result.updated == 1, result.to_dict()
        incident = Incident.objects.get(name="Outage")
        assert not incident.assets.exists()  # blank cell clears
        assert list(incident.threats.all()) == [linked["threat"]]  # column absent
        assert list(incident.entities.all()) == [linked["entity"]]

    def test_update_keeps_links_when_no_name_resolves(
        self, admin_user, domain_folder, linked, may_create
    ):
        may_create["value"] = False
        _import(admin_user, domain_folder, [{"name": "Outage", "assets": "Core DB"}])
        result = _import(
            admin_user,
            domain_folder,
            [{"name": "Outage", "assets": "Typo"}],
            mode=ConflictMode.UPDATE,
        )
        assert result.updated == 1
        assert result.warnings
        assert list(Incident.objects.get(name="Outage").assets.all()) == [
            linked["asset"]
        ]

    def test_team_owner(self, admin_user, domain_folder, root_folder, linked):
        team = Team.objects.create(name="SOC", folder=root_folder, leader=admin_user)
        _import(admin_user, domain_folder, [{"name": "Outage", "owner": "SOC"}])
        assert list(Incident.objects.get(name="Outage").owners.all()) == [Actor.objects.get(team=team)]

    def test_shipped_template(self, api_client, domain_folder, root_folder):
        Folder.objects.get_or_create(
            name="DEMO",
            parent_folder=root_folder,
            defaults={"content_type": Folder.ContentType.DOMAIN},
        )
        resp = _post_template(
            api_client, "incidents_template.xlsx", "Incident", domain_folder.id
        )
        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["created"] == 1
        incident = Incident.objects.get(ref_id="IN.01")
        assert incident.link == "https://tickets.example.com/IN-01"
        assert incident.reported_at is not None
        # The example names (owner, entity, ...) don't exist here: warned.
        assert results["warnings"]


AUTO = IncidentRecordConsumer.AUTO_CREATED_LABEL


def _labels(obj):
    return list(obj.filtering_labels.values_list("label", flat=True))


@pytest.mark.django_db
class TestIncidentAutoCreate:
    def test_missing_asset_threat_and_task_are_created_and_labelled(
        self, admin_user, domain_folder, linked, may_create
    ):
        result = _import(
            admin_user,
            domain_folder,
            [
                {
                    "name": "Outage",
                    "assets": "Core DB|Edge router",
                    "threats": "Ransomware|Insider sabotage",
                    "tasks": "Restore payments",
                    "entities": "Nobody Ltd",
                }
            ],
        )
        assert result.created == 1, result.to_dict()
        incident = Incident.objects.get(name="Outage")

        router = Asset.objects.get(name="Edge router")
        assert router.folder == domain_folder
        assert _labels(router) == [AUTO]
        assert _labels(linked["asset"]) == []  # existing ones untouched
        assert set(incident.assets.all()) == {linked["asset"], router}

        sabotage = Threat.objects.get(name="Insider sabotage")
        assert _labels(sabotage) == [AUTO]
        assert set(incident.threats.all()) == {linked["threat"], sabotage}

        task = TaskTemplate.objects.get(name="Restore payments")
        assert _labels(task) == [AUTO]
        assert not task.is_recurrent
        assert list(task.incidents.all()) == [incident]

        # Entities are never created; the counts reach the results.
        assert not Entity.objects.filter(name="Nobody Ltd").exists()
        assert "Could not resolve entities: Nobody Ltd" in result.warnings[0].error
        assert result.details == {
            "assets_auto_created": 1,
            "threats_auto_created": 1,
            "tasks_auto_created": 1,
        }

    def test_existing_task_is_linked_not_duplicated(
        self, admin_user, domain_folder, linked, may_create
    ):
        task = TaskTemplate.objects.create(
            name="Restore payments", ref_id="TK.1", folder=domain_folder
        )
        _import(admin_user, domain_folder, [{"name": "Outage", "tasks": "TK.1"}])
        assert list(task.incidents.values_list("name", flat=True)) == ["Outage"]
        assert TaskTemplate.objects.filter(name="Restore payments").count() == 1

    def test_same_missing_name_on_two_rows_is_created_once(
        self, admin_user, domain_folder, linked, may_create
    ):
        result = _import(
            admin_user,
            domain_folder,
            [
                {"name": "First", "threats": "Insider sabotage", "assets": "Edge"},
                {"name": "Second", "threats": "Insider sabotage", "assets": "Edge"},
            ],
        )
        assert result.created == 2, result.to_dict()
        assert Threat.objects.filter(name="Insider sabotage").count() == 1
        assert Asset.objects.filter(name="Edge").count() == 1
        assert Incident.objects.get(name="Second").threats.count() == 1

    def test_failed_row_rolls_back_what_it_created(
        self, admin_user, domain_folder, linked, may_create
    ):
        result = _import(
            admin_user,
            domain_folder,
            # A name over the length limit fails the incident itself.
            [{"name": "x" * 300, "assets": "Orphan"}],
            mode=ConflictMode.SKIP,
        )
        assert result.failed == 1, result.to_dict()
        assert not Asset.objects.filter(name="Orphan").exists()
        assert "assets_auto_created" not in result.details

    def test_update_mode_replaces_task_links(
        self, admin_user, domain_folder, linked, may_create
    ):
        _import(admin_user, domain_folder, [{"name": "Outage", "tasks": "One"}])
        _import(
            admin_user,
            domain_folder,
            [{"name": "Outage", "tasks": "Two"}],
            mode=ConflictMode.UPDATE,
        )
        incident = Incident.objects.get(name="Outage")
        assert list(incident.task_templates.values_list("name", flat=True)) == ["Two"]
        _import(
            admin_user,
            domain_folder,
            [{"name": "Outage", "severity": "minor"}],
            mode=ConflictMode.UPDATE,
        )
        assert incident.task_templates.count() == 1  # column absent: kept

    def test_unknown_domain_without_fallback_is_a_clear_error(
        self, admin_user, domain_folder, linked, may_create
    ):
        from unittest.mock import MagicMock

        request = MagicMock()
        request.user = admin_user
        consumer = IncidentRecordConsumer(
            BaseContext(request=request, folder_id=None, folders_map={})
        )
        result = consumer.process_records(
            [{"name": "Outage", "domain": "DEMO", "threats": "Ransomware"}]
        )
        assert result.failed == 1
        assert result.errors[0].error.startswith("Domain 'DEMO' not found")
        assert not Incident.objects.filter(name="Outage").exists()
