import importlib
from typing import Any
from uuid import UUID

import structlog
from django.db import models, transaction
from django.db.models import F

from ciso_assistant.settings import EMAIL_HOST, EMAIL_HOST_RESCUE
from core.models import *
from core.serializer_fields import (
    FieldsRelatedField,
    HashSlugRelatedField,
    PathField,
)
from core.utils import currency_symbol, time_state
from ebios_rm.models import EbiosRMStudy, Stakeholder
from tprm.models import Contract, Solution
from global_settings.utils import ff_is_enabled
from iam.models import *
from django.contrib.auth.models import Permission

from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from django.core.exceptions import ObjectDoesNotExist

from integrations.models import IntegrationConfiguration, SyncMapping

logger = structlog.get_logger(__name__)


class SerializerFactory:
    """Factory to get a serializer class from a list of modules.

    Attributes:
    modules (list): List of module names to search for the serializer.
    """

    def __init__(self, *modules: str):
        # Reverse to prioritize later modules
        self.modules = list(reversed(modules))

    def get_serializer(self, base_name: str, action: str):
        if action in ["list", "retrieve"]:
            serializer_name = f"{base_name}ReadSerializer"
        elif action in ["create", "update", "partial_update"]:
            serializer_name = f"{base_name}WriteSerializer"
        else:
            return None

        return self._get_serializer_class(serializer_name)

    def _get_serializer_class(self, serializer_name: str):
        for module_name in self.modules:
            try:
                serializer_module = importlib.import_module(module_name)
                serializer_class = getattr(serializer_module, serializer_name)
                return serializer_class
            except (ModuleNotFoundError, AttributeError):
                continue

        raise ValueError(
            f"Serializer {serializer_name} not found in any provided modules"
        )


class BaseModelSerializer(serializers.ModelSerializer):
    FLAGGED_FIELDS: dict[str, str] = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for field_name, flag_name in self.FLAGGED_FIELDS.items():
            if not ff_is_enabled(flag_name):
                self.fields.pop(field_name)

    def _check_object_perm(
        self,
        instance_or_data,
        action: str,
        *,
        folder: Folder | None = None,
        model: type[models.Model] | None = None,
    ) -> None:
        """Check that the requesting user has *action* permission on the resolved folder.

        `model` overrides the permission codename's model when the checked
        object is not an instance of the serializer's own model.
        """
        if folder is None:
            folder = Folder.get_folder(instance_or_data)
        if folder is None:
            return
        request = self.context.get("request")
        if request is None:
            return
        model = model or self.Meta.model
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(
                codename=f"{action}_{model._meta.model_name}",
            ),
            folder=folder,
        ):
            raise PermissionDenied(
                {
                    "folder": f"You do not have permission to {action} objects in this folder"
                }
            )

    def _ensure_immutable(self, field_name: str, value) -> None:
        """Raise PermissionDenied if a field differs from the persisted value.

        This treats null transitions as changes: None -> value, value -> None,
        and value -> different value are all blocked on update.
        """
        if self.instance is None:
            return
        current_id = getattr(self.instance, f"{field_name}_id", None)
        new_id = getattr(value, "id", None)
        if str(new_id) != str(current_id):
            raise PermissionDenied({field_name: "This field is immutable"})

    def update(self, instance: models.Model, validated_data: Any) -> models.Model:
        if hasattr(instance, "urn") and getattr(instance, "urn"):
            raise PermissionDenied({"urn": "Imported objects cannot be modified"})
        try:
            object_updated = super().update(instance, validated_data)
            return object_updated
        except Exception as e:
            logger.error(e)
            raise serializers.ValidationError(e.args[0])

    def create(self, validated_data: Any):
        logger.debug("validated data", **validated_data)
        folder = Folder.get_folder(validated_data)
        folder = folder if folder else Folder.get_root_folder()
        can_create_in_folder = RoleAssignment.is_access_allowed(
            user=self.context["request"].user,
            perm=Permission.objects.get(
                codename=f"add_{self.Meta.model._meta.model_name}",
                content_type__app_label=self.Meta.model._meta.app_label,
                content_type__model=self.Meta.model._meta.model_name,
            ),
            folder=folder,
        )
        if not can_create_in_folder:
            raise PermissionDenied(
                {
                    "folder": "You do not have permission to create objects in this folder"
                }
            )
        try:
            object_created = super().create(validated_data)
            return object_created
        except ValidationError as e:
            logger.error(e)
            raise serializers.ValidationError(e.args[0])

    def get_path(self, obj):
        """
        Gets the pre-calculated folder path for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            # Use the pre-calculated path data if available
            return optimized_data.get("paths", {}).get(obj.id, [])

        # Fallback for single object serialization (e.g., retrieve endpoint)
        # We manually serialize the folder objects to match the new optimized output
        folders = obj.get_folder_full_path()
        return [{"id": f.id, "name": f.name} for f in folders]

    class Meta:
        model: models.Model


class CollectionMembershipMixin(serializers.Serializer):
    """Stub until GenericCollection uses CollectionItem (upstream parity)."""

    genericcollection = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False
    )

    def validate(self, data):
        data = super().validate(data)
        data.pop("genericcollection", None)
        return data

    def create(self, validated_data):
        validated_data.pop("genericcollection", None)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("genericcollection", None)
        return super().update(instance, validated_data)


class AssignmentNotificationMixin:
    """No-op until object-assignment notification tasks are ported."""

    assignment_notifications: dict[str, str] = {}

    def save(self, **kwargs):
        return super().save(**kwargs)


class ReferentialSerializer(BaseModelSerializer):
    name = serializers.CharField(source="get_name_translated")
    description = serializers.CharField(
        source="get_description_translated", allow_blank=True, allow_null=True
    )
    annotation = serializers.CharField(
        source="get_annotation_translated", allow_blank=True, allow_null=True
    )

    class Meta:
        model: ReferentialObjectMixin
        exclude = ["translations"]


class AssessmentReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    perimeter = FieldsRelatedField(["id", "folder"])
    authors = FieldsRelatedField(many=True)
    reviewers = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()


# Risk Assessment


class RiskMatrixReadSerializer(ReferentialSerializer):
    folder = FieldsRelatedField()
    json_definition = serializers.JSONField(source="get_json_translated")
    library = FieldsRelatedField(["name", "id"])

    class Meta:
        model = RiskMatrix
        exclude = ["translations"]


class RiskMatrixWriteSerializer(RiskMatrixReadSerializer):
    pass


class RiskMatrixImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    class Meta:
        model = RiskMatrix
        fields = [
            "created_at",
            "updated_at",
            "urn",
            "name",
            "description",
            "ref_id",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "library",
            "is_enabled",
            "provider",
            "json_definition",
        ]


class VulnerabilityReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    applied_controls = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    security_exceptions = FieldsRelatedField(many=True)
    severity = serializers.CharField(source="get_severity_display")

    class Meta:
        model = Vulnerability
        exclude = ["created_at", "updated_at", "is_published"]


class VulnerabilityWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Vulnerability
        exclude = ["created_at", "updated_at", "is_published"]


class VulnerabilityImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = Vulnerability
        fields = [
            "ref_id",
            "name",
            "description",
            "folder",
            "status",
            "severity",
            "applied_controls",
            "created_at",
            "updated_at",
        ]


class RiskAcceptanceWriteSerializer(BaseModelSerializer):
    class Meta:
        model = RiskAcceptance
        exclude = ["accepted_at", "rejected_at", "revoked_at", "state"]


class RiskAcceptanceReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    risk_scenarios = FieldsRelatedField(many=True)
    approver = FieldsRelatedField(["id", "first_name", "last_name"])
    state = serializers.CharField(source="get_state_display")

    class Meta:
        model = RiskAcceptance
        fields = "__all__"


class PerimeterWriteSerializer(BaseModelSerializer):
    def validate_name(self, value):
        """
        Check that the folder perimeter name does not contain the character "/"
        """
        if "/" in value:
            raise serializers.ValidationError(
                "The name cannot contain '/' for a Perimeter."
            )
        return value

    class Meta:
        model = Perimeter
        exclude = ["created_at"]


class PerimeterReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    lc_status = serializers.CharField(source="get_lc_status_display")
    default_assignee = FieldsRelatedField(many=True)

    class Meta:
        model = Perimeter
        fields = "__all__"


class PerimeterImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Perimeter
        fields = [
            "ref_id",
            "name",
            "description",
            "folder",
            "lc_status",
            "created_at",
            "updated_at",
        ]


class RiskAssessmentWriteSerializer(BaseModelSerializer):
    def validate(self, attrs):
        if hasattr(self, "instance") and self.instance and self.instance.is_locked:
            # If we're unlocking (setting is_locked to False), allow the operation
            if "is_locked" in attrs and attrs["is_locked"] is False:
                return super().validate(attrs)

            # Otherwise, only allow modifying the is_locked field
            locked_fields = [field for field in attrs.keys() if field != "is_locked"]
            if locked_fields:
                raise serializers.ValidationError(
                    f"⚠️ Cannot modify the risk assessment attributes when it is locked. Only the 'Locked' field can be modified."
                )
        return super().validate(attrs)

    def update(self, instance, validated_data):
        # Check if status is changing to deprecated
        old_status = instance.status
        new_status = validated_data.get("status", old_status)

        # Auto-lock when status changes to deprecated
        if old_status != "deprecated" and new_status == "deprecated":
            validated_data["is_locked"] = True

        return super().update(instance, validated_data)

    class Meta:
        model = RiskAssessment
        exclude = ["created_at", "updated_at"]


class RiskAssessmentDuplicateSerializer(BaseModelSerializer):
    class Meta:
        model = RiskAssessment
        fields = ["name", "version", "perimeter", "description"]


class RiskAssessmentReadSerializer(AssessmentReadSerializer):
    path = PathField(read_only=True)
    str = serializers.CharField(source="__str__")
    perimeter = FieldsRelatedField(["id", "folder"])
    folder = FieldsRelatedField()
    risk_scenarios = FieldsRelatedField(many=True, fields=["id", "name", "ref_id"])
    risk_scenarios_count = serializers.IntegerField(source="risk_scenarios.count")
    risk_matrix = FieldsRelatedField()
    ebios_rm_study = FieldsRelatedField(["id", "name"])
    validation_flows = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "ref_id",
            "status",
            {"approver": ["id", "email", "first_name", "last_name"]},
        ],
        source="validationflow_set",
    )

    class Meta:
        model = RiskAssessment
        exclude = []


class RiskAssessmentImportExportSerializer(BaseModelSerializer):
    risk_matrix = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    perimeter = HashSlugRelatedField(slug_field="pk", read_only=True)
    ebios_rm_study = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = RiskAssessment
        fields = [
            "ref_id",
            "name",
            "version",
            "description",
            "folder",
            "perimeter",
            "eta",
            "due_date",
            "status",
            "observation",
            "risk_matrix",
            "ebios_rm_study",
            "created_at",
            "updated_at",
        ]


class AssetCapabilityReadSerializer(ReferentialSerializer):
    class Meta:
        model = AssetCapability
        exclude = ["translations"]


class AssetCapabilityWriteSerializer(AssetCapabilityReadSerializer):
    pass


class AssetWriteSerializer(BaseModelSerializer):
    ebios_rm_studies = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=EbiosRMStudy.objects.all(),
        required=False,
        allow_null=True,
        write_only=True,
    )
    parent_assets = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Asset.objects.all(),
        required=False,
    )
    support_assets = serializers.PrimaryKeyRelatedField(
        source="child_assets",
        many=True,
        queryset=Asset.objects.all(),
        required=False,
    )
    solutions = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Solution.objects.all(),
        required=False,
    )
    security_exceptions = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=SecurityException.objects.all(),
        required=False,
    )
    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=AppliedControl.objects.all(),
        required=False,
    )

    class Meta:
        model = Asset
        exclude = ["business_value"]

    def validate(self, data):
        parent_assets = data.get("parent_assets", [])
        support_assets = data.get("child_assets", [])
        """
        Check that the assets graph will not contain cycles
        """
        myset = set()
        if self.instance:
            myset = set([self.instance])
        if parent_assets:
            myset = myset | set(support_assets)

            for asset in parent_assets:
                if myset & set(asset.ancestors_plus_self()):
                    raise serializers.ValidationError(
                        "errorAssetGraphMustNotContainCycles"
                    )
        return data

    def create(self, validated_data):
        parent_assets = validated_data.pop("parent_assets", None)
        child_assets = validated_data.pop("child_assets", None)
        applied_controls = validated_data.pop("applied_controls", None)
        asset = super().create(validated_data)

        if parent_assets is not None:
            asset.parent_assets.set(parent_assets)
        if child_assets is not None:
            asset.child_assets.set(child_assets)
        if applied_controls is not None:
            asset.applied_controls.set(applied_controls)

        return asset

    def update(self, instance, validated_data):
        parent_assets = validated_data.pop("parent_assets", None)
        child_assets = validated_data.pop("child_assets", None)
        applied_controls = validated_data.pop("applied_controls", None)

        instance = super().update(instance, validated_data)

        # Set parent_assets and support_assets (child_assets) if provided
        if parent_assets is not None:
            instance.parent_assets.set(parent_assets)
        if child_assets is not None:
            instance.child_assets.set(child_assets)
        if applied_controls is not None:
            instance.applied_controls.set(applied_controls)

        return instance


class AssetReadSerializer(AssetWriteSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    parent_assets = FieldsRelatedField(many=True)
    support_assets = FieldsRelatedField(source="child_assets", many=True)
    owner = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    type = serializers.CharField(source="get_type_display")
    security_exceptions = FieldsRelatedField(many=True)
    personal_data = FieldsRelatedField(many=True)
    asset_class = FieldsRelatedField(["id", "name"])
    overridden_children_capabilities = FieldsRelatedField(["id", "name"], many=True)
    solutions = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)

    children_assets = serializers.SerializerMethodField()
    security_objectives = serializers.SerializerMethodField()
    disaster_recovery_objectives = serializers.SerializerMethodField()
    security_capabilities = serializers.SerializerMethodField()
    recovery_capabilities = serializers.SerializerMethodField()
    security_objectives_comparison = serializers.SerializerMethodField()
    recovery_objectives_comparison = serializers.SerializerMethodField()

    def get_children_assets(self, obj):
        """
        Gets pre-calculated descendant IDs for list views, with a fallback for detail views.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            # Use pre-calculated data if available
            return optimized_data.get("descendants", {}).get(obj.id, [])

        # Fallback for single object serialization
        return obj.children_assets.annotate(str=F("name")).values("id", "str")

    def get_security_objectives(self, obj):
        """
        Gets pre-calculated security objectives for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("security_objectives", {}).get(obj.id, [])

        # Fallback for single object serialization
        return obj.get_security_objectives_display()

    def get_disaster_recovery_objectives(self, obj):
        """
        Gets pre-calculated disaster recovery objectives for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("disaster_recovery_objectives", {}).get(
                obj.id, []
            )

        # Fallback for single object serialization
        return obj.get_disaster_recovery_objectives_display()

    def get_security_capabilities(self, obj):
        """
        Gets pre-calculated security capabilities for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("security_capabilities", {}).get(obj.id, [])

        # Fallback for single object serialization
        return obj.get_security_capabilities_display()

    def get_recovery_capabilities(self, obj):
        """
        Gets pre-calculated recovery capabilities for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("recovery_capabilities", {}).get(obj.id, [])

        # Fallback for single object serialization
        return obj.get_recovery_capabilities_display()

    def get_security_objectives_comparison(self, obj):
        """
        Gets comparison of security objectives vs capabilities with verdict.
        """
        return obj.get_security_objectives_comparison()

    def get_recovery_objectives_comparison(self, obj):
        """
        Gets comparison of recovery objectives vs capabilities with verdict.
        """
        return obj.get_recovery_objectives_comparison()


class AssetImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    parent_assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = Asset
        fields = [
            "type",
            "name",
            "description",
            "reference_link",
            "security_objectives",
            "disaster_recovery_objectives",
            "parent_assets",
            "folder",
            "created_at",
            "updated_at",
        ]


class AssetClassReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    parent = FieldsRelatedField()
    full_path = serializers.CharField()

    class Meta:
        model = AssetClass
        exclude = ["created_at", "updated_at", "folder", "is_published"]


class AssetClassWriteSerializer(BaseModelSerializer):
    class Meta:
        model = AssetClass
        exclude = ["created_at", "updated_at", "folder", "is_published"]


class ReferenceControlWriteSerializer(BaseModelSerializer):
    class Meta:
        model = ReferenceControl
        exclude = ["translations"]


class ReferenceControlReadSerializer(ReferentialSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id"])
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)

    class Meta:
        model = ReferenceControl
        exclude = ["translations"]


class ReferenceControlImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = ReferenceControl
        fields = [
            "ref_id",
            "name",
            "description",
            "urn",
            "provider",
            "category",
            "csf_function",
            "typical_evidence",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "folder",
            "library",
            "created_at",
            "updated_at",
        ]


"""class LibraryReadSerializer(BaseModelSerializer):
    class Meta:
        model = LoadedLibrary
        fields = "__all__"


class LibraryWriteSerializer(BaseModelSerializer):
    class Meta:
        model = LoadedLibrary
        fields = "__all__"
"""


class ThreatWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Threat
        exclude = ["translations"]


class ThreatReadSerializer(ReferentialSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id"])
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)

    class Meta:
        model = Threat
        exclude = ["translations"]


class ThreatImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Threat
        fields = [
            "created_at",
            "updated_at",
            "folder",
            "urn",
            "ref_id",
            "provider",
            "name",
            "description",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "library",
        ]


class RiskScenarioWriteSerializer(BaseModelSerializer):
    # Note: Inherent risk fields are always accepted for writing,
    # but only displayed when inherent_risk feature flag is enabled
    FLAGGED_FIELDS = {}

    risk_matrix = serializers.PrimaryKeyRelatedField(
        read_only=True, source="risk_assessment.risk_matrix"
    )

    def validate(self, attrs):
        if (
            hasattr(self, "instance")
            and self.instance
            and self.instance.risk_assessment.is_locked
        ):
            raise serializers.ValidationError(
                "⚠️ Cannot modify the risk scenario when the risk assessment is locked."
            )

        antecedent_scenarios = attrs.get("antecedent_scenarios", [])
        consequent_scenarios = attrs.get("consequent_scenarios", [])

        # Check that the scenario graph will not contain cycles
        myset = set()
        if self.instance:
            myset = set([self.instance])

        if antecedent_scenarios:
            # Add all consequent scenarios to the set
            if self.instance:
                myset = myset | set(self.instance.consequent_scenarios.all())

            for scenario in antecedent_scenarios:
                if myset & set(scenario.ancestors_plus_self()):
                    raise serializers.ValidationError(
                        {
                            "antecedent_scenarios": "errorRiskScenarioGraphMustNotContainCycles"
                        }
                    )

        return super().validate(attrs)

    def create(self, validated_data: Any):
        owner_data = validated_data.get("owner", [])
        scenario = super().create(validated_data)

        if owner_data:
            self._send_assignment_notifications(
                scenario, [actor.id for actor in owner_data]
            )

        return scenario

    def update(self, instance, validated_data):
        old_owner_ids = set(instance.owner.values_list("id", flat=True))

        updated_instance = super().update(instance, validated_data)

        new_owner_ids = set(updated_instance.owner.values_list("id", flat=True))
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_ids)
            )

        return updated_instance

    def _send_assignment_notifications(self, scenario, owner_ids):
        """Send assignment notifications to newly-assigned risk scenario owners."""
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_risk_scenario_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_risk_scenario_assignment_notification(
                    scenario.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send RiskScenario assignment notification: {str(e)}"
            )

    class Meta:
        model = RiskScenario
        fields = "__all__"


class RiskScenarioReadSerializer(RiskScenarioWriteSerializer):
    risk_assessment = FieldsRelatedField(["id", "name", "is_locked"])
    risk_matrix = FieldsRelatedField(source="risk_assessment.risk_matrix")
    perimeter = FieldsRelatedField(
        source="risk_assessment.perimeter", fields=["id", "name", "folder"]
    )
    version = serializers.StringRelatedField(source="risk_assessment.version")
    operational_scenario = FieldsRelatedField(["id", "name", "ebios_rm_study"])
    threats = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    qualifications = FieldsRelatedField(many=True)
    risk_origin = FieldsRelatedField(["id", "name", "description"])
    antecedent_scenarios = FieldsRelatedField(
        many=True, fields=["id", "ref_id", "name"]
    )

    treatment = serializers.CharField()

    inherent_proba = serializers.JSONField(source="get_inherent_proba")
    inherent_impact = serializers.JSONField(source="get_inherent_impact")
    inherent_level = serializers.JSONField(source="get_inherent_risk")
    current_proba = serializers.JSONField(source="get_current_proba")
    current_impact = serializers.JSONField(source="get_current_impact")
    current_level = serializers.JSONField(source="get_current_risk")
    residual_proba = serializers.JSONField(source="get_residual_proba")
    residual_impact = serializers.JSONField(source="get_residual_impact")
    residual_level = serializers.JSONField(source="get_residual_risk")

    strength_of_knowledge = serializers.JSONField(source="get_strength_of_knowledge")

    applied_controls = FieldsRelatedField(many=True)
    existing_applied_controls = FieldsRelatedField(many=True)

    owner = FieldsRelatedField(many=True)
    security_exceptions = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(many=True)

    within_tolerance = serializers.CharField()


class RiskScenarioImportExportSerializer(BaseModelSerializer):
    threats = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)
    risk_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    vulnerabilities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    existing_applied_controls = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    qualifications = serializers.SlugRelatedField(
        slug_field="name", read_only=True, many=True
    )

    class Meta:
        model = RiskScenario
        fields = [
            "ref_id",
            "name",
            "description",
            "risk_assessment",
            "treatment",
            "threats",
            "vulnerabilities",
            "assets",
            "existing_applied_controls",
            "applied_controls",
            "current_proba",
            "current_impact",
            "residual_proba",
            "residual_impact",
            "strength_of_knowledge",
            "justification",
            "created_at",
            "updated_at",
            "qualifications",
        ]


class AppliedControlWriteSerializer(BaseModelSerializer):
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )
    requirement_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RequirementAssessment.objects.all(), required=False
    )
    stakeholders = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Stakeholder.objects.all()
    )
    cost = serializers.JSONField(required=False, allow_null=True)
    integration_config = serializers.PrimaryKeyRelatedField(
        required=False,
        allow_null=True,
        queryset=IntegrationConfiguration.objects.all(),
        write_only=True,
    )
    remote_object_id = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, write_only=True
    )
    create_remote_object = serializers.BooleanField(
        required=False, default=False, write_only=True
    )

    def create(self, validated_data: Any):
        validated_data.pop("create_remote_object", None)
        validated_data.pop("remote_object_id", None)
        validated_data.pop("integration_config", None)

        # Pop M2M fields before super().create() - DRF handles them after object creation
        owner_data = validated_data.pop("owner", [])
        findings = validated_data.pop("findings", [])
        
        applied_control = super().create(validated_data)
        
        # Set M2M relationships manually
        if owner_data:
            applied_control.owner.set(owner_data)
        if findings:
            applied_control.findings.set(findings)

        # Send notification to newly assigned owners
        logger.info(f"AppliedControl created: {applied_control.id}, owner_data: {owner_data}")
        if owner_data:
            owner_ids = [actor.id for actor in owner_data]
            logger.info(f"Sending notifications to owner_ids: {owner_ids}")
            self._send_assignment_notifications(applied_control, owner_ids)
        else:
            logger.info("No owners assigned, skipping notification")

        return applied_control

    def update(self, instance, validated_data):
        # Track old owners before update
        old_owner_ids = set(instance.owner.values_list("id", flat=True))

        updated_instance = super().update(instance, validated_data)

        # Get new owners after update
        new_owner_ids = set(updated_instance.owner.values_list("id", flat=True))

        # Send notifications only to newly assigned owners
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_ids)
            )

        return updated_instance

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        sync_mappings = [
            {
                "id": mapping.id,
                "remote_id": mapping.remote_id,
                "sync_status": mapping.sync_status,
                "last_synced_at": mapping.last_synced_at,
                "last_sync_direction": mapping.last_sync_direction,
                "error_message": mapping.error_message,
                "provider": mapping.configuration.provider.name,
            }
            for mapping in SyncMapping.objects.filter(local_object_id=instance.id).only(
                "id",
                "remote_id",
                "sync_status",
                "last_synced_at",
                "last_sync_direction",
                "error_message",
                "configuration__provider__name",
            )
        ]
        if sync_mappings:
            ret["sync_mappings"] = sync_mappings
        return ret

    def _send_assignment_notifications(self, applied_control, owner_ids):
        """Send assignment notifications to the specified owners"""
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_applied_control_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                # Queue the task for async execution
                send_applied_control_assignment_notification(
                    applied_control.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send AppliedControl assignment notification: {str(e)}"
            )

    class Meta:
        model = AppliedControl
        fields = "__all__"
        read_only_fields = ["urn", "library"]


class AppliedControlReadSerializer(AppliedControlWriteSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    library = FieldsRelatedField()
    reference_control = FieldsRelatedField()
    priority = serializers.CharField(source="get_priority_display")
    category = serializers.CharField(
        source="get_category_display"
    )  # type : get_type_display
    csf_function = serializers.CharField(
        source="get_csf_function_display"
    )  # type : get_type_display
    evidences = FieldsRelatedField(many=True)
    objectives = FieldsRelatedField(many=True)
    effort = serializers.CharField(source="get_effort_display")
    control_impact = serializers.CharField(source="get_control_impact_display")
    cost = serializers.JSONField()
    annual_cost = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )
    currency = serializers.SerializerMethodField()
    annual_cost_display = serializers.SerializerMethodField()
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    assets = FieldsRelatedField(many=True)

    ranking_score = serializers.IntegerField(source="get_ranking_score")
    owner = FieldsRelatedField(many=True)
    security_exceptions = FieldsRelatedField(many=True)
    state = serializers.SerializerMethodField()
    findings_count = serializers.IntegerField(source="findings.count")
    is_assigned = serializers.BooleanField(read_only=True)

    def get_state(self, obj):
        if not obj.eta:
            return None
        return time_state(obj.eta.isoformat())

    def get_currency(self, obj):
        if not obj.cost:
            return "SAR"  # Default currency
        return obj.cost.get("currency", "SAR")

    def get_annual_cost_display(self, obj):
        annual_cost = obj.annual_cost
        if annual_cost == 0:
            return ""
        currency = currency_symbol(self.get_currency(obj))
        return f"{annual_cost:,.2f} {currency}"

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if self.context.get("action") == "retrieve":
            sync_mappings = [
                {
                    "id": mapping.id,
                    "remote_id": mapping.remote_id,
                    "sync_status": mapping.sync_status,
                    "last_synced_at": mapping.last_synced_at,
                    "last_sync_direction": mapping.last_sync_direction,
                    "error_message": mapping.error_message,
                    "provider": mapping.configuration.provider.name,
                }
                for mapping in SyncMapping.objects.filter(local_object_id=instance.id)
                .select_related("configuration__provider")
                .only(
                    "id",
                    "remote_id",
                    "sync_status",
                    "last_synced_at",
                    "last_sync_direction",
                    "error_message",
                    "configuration__provider__name",
                )
            ]
            if sync_mappings:
                ret["sync_mappings"] = sync_mappings
        return ret


class ActionPlanSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    reference_control = FieldsRelatedField()
    priority = serializers.CharField(source="get_priority_display")
    category = serializers.CharField(
        source="get_category_display"
    )  # type : get_type_display
    csf_function = serializers.CharField(
        source="get_csf_function_display"
    )  # type : get_type_display
    evidences = FieldsRelatedField(many=True)
    effort = serializers.CharField(source="get_effort_display")
    control_impact = serializers.CharField(source="get_control_impact_display")
    status = serializers.CharField(source="get_status_display")
    cost = serializers.JSONField()
    annual_cost = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )

    ranking_score = serializers.IntegerField(source="get_ranking_score")
    owner = FieldsRelatedField(many=True)

    class Meta:
        model = AppliedControl
        fields = "__all__"


class ComplianceAssessmentActionPlanSerializer(ActionPlanSerializer):
    requirement_assessments = serializers.SerializerMethodField(
        method_name="get_requirement_assessments"
    )

    def get_requirement_assessments(self, obj):
        pk = self.context.get("pk")
        if pk is None:
            return None
        requirement_assessments = RequirementAssessment.objects.filter(
            compliance_assessment=pk, applied_controls=obj
        )
        return [
            {
                "str": str(req.requirement.safe_display_str),
                "id": str(req.id),
            }
            for req in requirement_assessments
        ]

    class Meta:
        model = AppliedControl
        fields = [
            "id",
            "ref_id",
            "name",
            "description",
            "folder",
            "status",
            "eta",
            "expiry_date",
            "priority",
            "category",
            "csf_function",
            "effort",
            "control_impact",
            "cost",
            "annual_cost",
            "ranking_score",
            "requirement_assessments",
            "reference_control",
            "evidences",
            "owner",
        ]


class RiskAssessmentActionPlanSerializer(ActionPlanSerializer):
    risk_scenarios = serializers.SerializerMethodField(method_name="get_risk_scenarios")

    def get_risk_scenarios(self, obj):
        pk = self.context.get("pk")
        if pk is None:
            return None
        risk_scenarios = (
            RiskScenario.objects.filter(risk_assessment=pk)
            .filter(Q(applied_controls=obj) | Q(existing_applied_controls=obj))
            .distinct()
        )
        return [
            {
                "str": str(req.ref_id + " - " + req.name),
                "id": str(req.id),
            }
            for req in risk_scenarios
        ]

    class Meta:
        model = AppliedControl
        fields = [
            "id",
            "ref_id",
            "name",
            "description",
            "folder",
            "status",
            "eta",
            "expiry_date",
            "priority",
            "category",
            "csf_function",
            "effort",
            "control_impact",
            "cost",
            "annual_cost",
            "ranking_score",
            "risk_scenarios",
            "reference_control",
            "evidences",
            "owner",
        ]


class AppliedControlDuplicateSerializer(BaseModelSerializer):
    class Meta:
        model = AppliedControl
        fields = ["name", "description", "folder"]


class AppliedControlImportExportSerializer(BaseModelSerializer):
    reference_control = HashSlugRelatedField(slug_field="pk", read_only=True)
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    objectives = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = AppliedControl
        fields = [
            "folder",
            "ref_id",
            "name",
            "description",
            "priority",
            "reference_control",
            "created_at",
            "updated_at",
            "category",
            "csf_function",
            "status",
            "start_date",
            "eta",
            "expiry_date",
            "link",
            "effort",
            "control_impact",
            "cost",
            "evidences",
            "objectives",
        ]


class PolicyWriteSerializer(AppliedControlWriteSerializer):
    def _send_assignment_notifications(self, policy, owner_ids):
        """Send assignment notifications to newly-assigned policy owners.

        Overrides the AppliedControl version so the email deep link points to
        the dedicated /policies/<id> page rather than /applied-controls/<id>.
        """
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_policy_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_policy_assignment_notification(policy.id, assigned_emails)
        except Exception as e:
            logger.error(f"Failed to send Policy assignment notification: {str(e)}")

    class Meta:
        model = Policy
        fields = "__all__"


class PolicyReadSerializer(AppliedControlReadSerializer):
    path = PathField(read_only=True)
    validation_flows = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "ref_id",
            "status",
            {"approver": ["id", "email", "first_name", "last_name"]},
        ],
        source="validationflow_set",
    )

    class Meta:
        model = Policy
        fields = "__all__"


class ActorReadSerializer(BaseModelSerializer):
    specific = FieldsRelatedField()
    str = serializers.CharField(source="__str__")

    class Meta:
        model = Actor
        fields = ["id", "str", "type", "specific"]


class TeamWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Team
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "team_email",
            "leader",
            "deputies",
            "members",
        ]


class TeamReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    leader = FieldsRelatedField()
    deputies = FieldsRelatedField(many=True)
    members = FieldsRelatedField(many=True)

    class Meta:
        model = Team
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "team_email",
            "leader",
            "deputies",
            "members",
        ]


class UserReadSerializer(BaseModelSerializer):
    user_groups = FieldsRelatedField(fields=["builtin", "id"], many=True)
    has_mfa_enabled = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "is_active",
            "date_joined",
            "user_groups",
            "keep_local_login",
            "is_third_party",
            "observation",
            "has_mfa_enabled",
            "expiry_date",
            "is_superuser",
        ]


class UserRolesOnFolderSerializer(BaseModelSerializer):
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "first_name", "last_name", "is_active", "roles"]

    def get_roles(self, obj):
        return [
            {"str": str(role)}
            for role in self.context["user_roles_map"].get(obj.id, [])
        ]


class UserWriteSerializer(BaseModelSerializer):
    is_local = serializers.BooleanField(required=False)

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "is_active",
            "date_joined",
            "user_groups",
            "keep_local_login",
            "is_third_party",
            "is_local",
            "observation",
            "expiry_date",
            "is_superuser",
        ]

    def validate_email(self, email):
        validate_email(email)
        return email

    def create(self, validated_data):
        send_mail = EMAIL_HOST or EMAIL_HOST_RESCUE
        if not RoleAssignment.is_access_allowed(
            user=self.context["request"].user,
            perm=Permission.objects.get(
                codename="add_user",
                content_type__app_label=User._meta.app_label,
                content_type__model=User._meta.model_name,
            ),
            folder=Folder.get_root_folder(),
        ):
            raise PermissionDenied(
                {"error": ["You do not have permission to create users"]}
            )
        try:
            user = User.objects.create_user(**validated_data)
        except Exception as e:
            logger.error(e)
            if (
                User.objects.filter(email=validated_data["email"]).exists()
                and send_mail
            ):
                logger.warning("mailing failed")
                raise serializers.ValidationError(
                    {
                        "warning": [
                            "User created successfully but an error occurred while sending the email"
                        ]
                    }
                )
            else:
                raise serializers.ValidationError(
                    {"error": ["An error occurred while creating the user"]}
                )
        return user

    def update(self, instance: User, validated_data: Any) -> User:
        user_groups_data = validated_data.get("user_groups")
        if user_groups_data is not None:
            initial_groups = set(instance.user_groups.all())
            new_groups = set(group for group in user_groups_data)

            if initial_groups != new_groups:
                logger.info(
                    "user groups updated",
                    user=instance,
                    initial_user_groups=initial_groups,
                    new_user_groups=new_groups,
                )
                # instance.user_groups.set(user_groups_data)
        return super().update(instance, validated_data)


class UserGroupReadSerializer(BaseModelSerializer):
    path = PathField(source="get_folder_full_path", read_only=True)
    name = serializers.CharField(source="__str__")
    localization_dict = serializers.JSONField(source="get_localization_dict")
    folder = FieldsRelatedField()

    class Meta:
        model = UserGroup
        fields = "__all__"


class UserGroupWriteSerializer(BaseModelSerializer):
    class Meta:
        model = UserGroup
        fields = "__all__"


class PermissionReadSerializer(BaseModelSerializer):
    content_type = FieldsRelatedField(fields=["id", "app_label", "model"])
    normalized_model = serializers.SerializerMethodField()
    normalized_codename = serializers.SerializerMethodField()

    class Meta:
        model = Permission
        fields = "__all__"

    def get_normalized_model(self, obj):
        model_class = obj.content_type.model_class()
        return (
            model_class.__name__ if model_class else obj.content_type.model.capitalize()
        )

    def get_normalized_codename(self, obj):
        model_class = obj.content_type.model_class()
        model_name = (
            model_class.__name__ if model_class else obj.content_type.model.capitalize()
        )
        return f"{obj.codename.split('_')[0]}{model_name}"


class PermissionWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Permission
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.read_only = True


class RoleAssignmentReadSerializer(BaseModelSerializer):
    class Meta:
        model = RoleAssignment
        fields = "__all__"


class RoleAssignmentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = RoleAssignment
        fields = "__all__"


class FolderWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Folder
        exclude = [
            "builtin",
            "content_type",
        ]

    def validate_name(self, value):
        """
        Check that the folder name does not contain the character "/"
        """
        if "/" in value:
            raise serializers.ValidationError(
                "The name cannot contain '/' for a Folder."
            )
        return value

    def validate_parent_folder(self, value):
        """
        If parent_folder is empty or None, default to the root folder.
        """
        if not value:
            return Folder.get_root_folder()
        return value


class FolderReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    parent_folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)

    content_type = serializers.CharField(source="get_content_type_display")

    class Meta:
        model = Folder
        fields = "__all__"


class FolderImportExportSerializer(BaseModelSerializer):
    parent_folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Folder
        fields = [
            "parent_folder",
            "name",
            "description",
            "content_type",
            "created_at",
            "updated_at",
        ]


# Compliance Assessment


class FrameworkReadSerializer(ReferentialSerializer):
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id"])
    reference_controls = FieldsRelatedField(many=True)
    is_dynamic = serializers.BooleanField(read_only=True)

    class Meta:
        model = Framework
        exclude = ["translations"]


class FrameworkWriteSerializer(FrameworkReadSerializer):
    pass


class FrameworkImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    class Meta:
        model = Framework
        fields = [
            "urn",
            "ref_id",
            "name",
            "library",
            "min_score",
            "max_score",
            "implementation_groups_definition",
            "provider",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "created_at",
            "updated_at",
        ]


class RequirementNodeReadSerializer(ReferentialSerializer):
    reference_controls = FieldsRelatedField(many=True)
    threats = FieldsRelatedField(many=True)
    display_short = serializers.CharField()
    display_long = serializers.CharField()

    class Meta:
        model = RequirementNode
        exclude = ["translations"]


class RequirementNodeWriteSerializer(RequirementNodeReadSerializer):
    pass


class EvidenceReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    attachment = serializers.SerializerMethodField()
    size = serializers.CharField(source="get_size")
    folder = FieldsRelatedField()
    applied_controls = FieldsRelatedField(many=True)
    requirement_assessments = FieldsRelatedField(many=True)
    contracts = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    owner = FieldsRelatedField(many=True)
    status = serializers.CharField(source="get_status_display")
    link = serializers.SerializerMethodField()
    indexing_status = serializers.SerializerMethodField()
    indexing_error = serializers.SerializerMethodField()
    indexing_updated_at = serializers.SerializerMethodField()

    def _latest_revision_for_indexing(self, obj):
        """Latest EvidenceRevision by version (aligns with attachment / FileSearchTable)."""
        revs = list(obj.revisions.all())
        if not revs:
            return None
        return max(revs, key=lambda r: (r.version, str(r.pk)))

    def get_attachment(self, obj):
        last_revision = obj.last_revision
        if last_revision and last_revision.attachment:
            return last_revision.attachment.url
        return None

    def get_link(self, obj):
        last_revision = obj.last_revision
        return last_revision.link if last_revision else None

    def _get_file_search(self, obj):
        """Return FileSearchTable for the latest revision with a file attachment."""
        rev = self._latest_revision_for_indexing(obj)
        if not rev or not rev.attachment:
            return None
        try:
            return rev.file_search
        except ObjectDoesNotExist:
            return None
        except Exception:
            return None

    def get_indexing_status(self, obj):
        rev = self._latest_revision_for_indexing(obj)
        if not rev or not rev.attachment:
            return None
        fs = self._get_file_search(obj)
        if fs is None:
            return "not_started"
        return fs.upload_status

    def get_indexing_error(self, obj):
        fs = self._get_file_search(obj)
        return fs.error_message if fs else None

    def get_indexing_updated_at(self, obj):
        fs = self._get_file_search(obj)
        return fs.updated_at.isoformat() if fs and fs.updated_at else None

    def to_representation(self, instance):
        """
        List/table views map a fixed set of keys from JSON (`tableSourceMapper`).
        With Meta.fields = '__all__', extra SerializerMethodFields may be omitted
        from the output; merge indexing fields explicitly so they match
        FileSearchTable.upload_status.
        """
        data = super().to_representation(instance)
        data["indexing_status"] = self.get_indexing_status(instance)
        data["indexing_error"] = self.get_indexing_error(instance)
        data["indexing_updated_at"] = self.get_indexing_updated_at(instance)
        return data

    class Meta:
        model = Evidence
        fields = "__all__"


class EvidenceWriteSerializer(BaseModelSerializer):
    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True, queryset=AppliedControl.objects.all(), required=False
    )
    requirement_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RequirementAssessment.objects.all(), required=False
    )
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )
    findings_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=FindingsAssessment.objects.all(), required=False
    )
    timeline_entries = serializers.PrimaryKeyRelatedField(
        many=True, queryset=TimelineEntry.objects.all(), required=False
    )
    contracts = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Contract.objects.all(), required=False
    )
    owner = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Actor.objects.all(), required=False
    )
    attachment = serializers.FileField(required=False)
    link = serializers.URLField(required=False)

    class Meta:
        model = Evidence
        exclude = ["is_published"]

    def create(self, validated_data):
        attachment = validated_data.pop("attachment", None)
        link = validated_data.pop("link", None)

        evidence = super().create(validated_data)

        EvidenceRevision.objects.get_or_create(
            evidence=evidence, defaults={"link": link, "attachment": attachment}
        )

        # Notify newly-assigned owners. The owner M2M was already written by
        # super().create(), so we read it back from the instance.
        owner_ids = list(evidence.owner.values_list("id", flat=True))
        if owner_ids:
            self._send_assignment_notifications(evidence, owner_ids)

        return evidence

    def update(self, instance, validated_data):
        # Track old folder before update
        old_folder_id = instance.folder_id
        # Snapshot existing owners so we only notify newly-added ones.
        old_owner_ids = set(instance.owner.values_list("id", flat=True))
        old_status = instance.status

        # Handle properly owner field cleaning
        owners = validated_data.get("owner", None)
        instance = super().update(instance, validated_data)
        if not owners:
            instance.owner.set([])

        # Update all EvidenceRevisions' folder if the Evidence's folder changed
        if old_folder_id != instance.folder_id:
            EvidenceRevision.objects.filter(evidence=instance).update(
                folder=instance.folder
            )

        new_owner_ids = set(instance.owner.values_list("id", flat=True))
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(instance, list(newly_assigned_ids))

        if old_status != instance.status and instance.status in (
            Evidence.Status.APPROVED,
            Evidence.Status.REJECTED,
            Evidence.Status.EXPIRED,
        ):
            # Best-effort only — email failures must never block status updates.
            try:
                self._send_outcome_notification(instance, instance.status)
            except Exception as e:
                logger.error(
                    "Failed to send Evidence outcome notification",
                    evidence_id=str(instance.id),
                    new_status=instance.status,
                    error=str(e),
                )

        return instance

    def _send_outcome_notification(self, evidence, new_status):
        """Notify owners (and linked control owners on approval) of lifecycle outcomes."""
        from .tasks import send_evidence_outcome_notification

        decider_user_id = None
        try:
            user = self.context["request"].user
            if user and getattr(user, "is_authenticated", False):
                decider_user_id = user.pk
        except (KeyError, AttributeError, TypeError):
            pass

        send_evidence_outcome_notification(
            evidence.pk, new_status, decider_user_id=decider_user_id
        )

    def _send_assignment_notifications(self, evidence, owner_ids):
        """Send assignment notifications to the specified owners.

        Mirrors AppliedControlWriteSerializer._send_assignment_notifications:
        a synchronous call into core.tasks via the Muraji email API. Failures
        are caught so a flaky email path never blocks the write.
        """
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_evidence_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_evidence_assignment_notification(evidence.id, assigned_emails)
        except Exception as e:
            logger.error(
                f"Failed to send Evidence assignment notification: {str(e)}"
            )

    def to_representation(self, instance):
        """Include link and attachment from the latest revision in the response"""
        data = super().to_representation(instance)

        # Add revision fields to the response
        latest_revision = instance.last_revision
        if latest_revision:
            data["link"] = latest_revision.link
            data["attachment"] = (
                latest_revision.attachment.url if latest_revision.attachment else None
            )
        else:
            data["link"] = None
            data["attachment"] = None

        return data


class EvidenceImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Evidence
        fields = [
            "folder",
            "name",
            "description",
            "created_at",
            "updated_at",
            "status",
            "expiry_date",
        ]


class EvidenceRevisionReadSerializer(BaseModelSerializer):
    attachment = serializers.CharField(source="filename")
    size = serializers.CharField(source="get_size")
    evidence = FieldsRelatedField()
    folder = FieldsRelatedField()
    str = serializers.CharField(source="__str__")
    task_node = FieldsRelatedField()
    file_search = serializers.SerializerMethodField()

    class Meta:
        model = EvidenceRevision
        fields = "__all__"
    
    def get_file_search(self, obj):
        """Get Gemini File Search Store data if available."""
        try:
            fs = getattr(obj, 'file_search', None)
            if fs is not None:
                return {
                    'gemini_document_id': fs.gemini_document_id,
                    'gemini_document_ids': fs.all_document_ids(),
                    'chunk_count': fs.chunk_count,
                    'gemini_store_id': fs.gemini_store_id,
                    'upload_status': fs.upload_status,
                    'updated_at': fs.updated_at.isoformat() if fs.updated_at else None,
                }
        except Exception:
            pass
        return None


class EvidenceRevisionWriteSerializer(BaseModelSerializer):
    class Meta:
        model = EvidenceRevision
        fields = "__all__"

    def create(self, validated_data):
        evidence = validated_data["evidence"]
        max_version = EvidenceRevision.objects.filter(evidence=evidence).aggregate(
            models.Max("version")
        )["version__max"]
        validated_data["version"] = (max_version or 0) + 1
        # Update evidence status to in_review when a new revision is submitted
        evidence.status = Evidence.Status.IN_REVIEW
        evidence.save()
        return super().create(validated_data)


class EvidenceRevisionImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidence = HashSlugRelatedField(slug_field="pk", read_only=True)
    attachment = serializers.CharField(allow_blank=True)
    size = serializers.CharField(source="get_size", read_only=True)
    attachment_hash = serializers.CharField(read_only=True)

    class Meta:
        model = EvidenceRevision
        fields = [
            "folder",
            "evidence",
            "observation",
            "version",
            "attachment",
            "link",
            "created_at",
            "updated_at",
            "size",
            "attachment_hash",
        ]


class AttachmentUploadSerializer(serializers.Serializer):
    attachment = serializers.FileField(required=True)

    class Meta:
        model = Evidence
        fields = ["attachment"]


class OrganisationObjectiveReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    assets = FieldsRelatedField(many=True)
    issues = FieldsRelatedField(many=True)
    tasks = FieldsRelatedField(many=True)
    metrics = FieldsRelatedField(many=True)
    status = serializers.CharField(source="get_status_display")
    health = serializers.CharField(source="get_health_display")
    assigned_to = FieldsRelatedField(many=True)

    class Meta:
        model = OrganisationObjective
        fields = "__all__"


class OrganisationObjectiveWriteSerializer(BaseModelSerializer):
    class Meta:
        model = OrganisationObjective
        fields = "__all__"

    def create(self, validated_data: Any):
        return super().create(validated_data)


class OrganisationIssueReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    assets = FieldsRelatedField(many=True)
    category = serializers.CharField(source="get_category_display")
    origin = serializers.CharField(source="get_origin_display")

    class Meta:
        model = OrganisationIssue
        fields = "__all__"


class OrganisationIssueWriteSerializer(BaseModelSerializer):
    class Meta:
        model = OrganisationIssue
        fields = "__all__"

    def create(self, validated_data: Any):
        return super().create(validated_data)


class CampaignReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    compliance_assessments = FieldsRelatedField(many=True)
    perimeters = FieldsRelatedField(many=True)
    frameworks = FieldsRelatedField(many=True)
    status = serializers.CharField(source="get_status_display")
    framework = FieldsRelatedField(
        [
            "id",
            "min_score",
            "max_score",
            "implementation_groups_definition",
            "ref_id",
            "reference_controls",
        ]
    )

    class Meta:
        model = Campaign
        fields = "__all__"


class CampaignWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Campaign
        fields = "__all__"

    def create(self, validated_data: Any):
        return super().create(validated_data)


class ComplianceAssessmentReadSerializer(AssessmentReadSerializer):
    path = PathField(read_only=True)
    perimeter = FieldsRelatedField(["id", "folder"])
    folder = FieldsRelatedField()
    campaign = FieldsRelatedField()
    # The binder raised from this audit's requirements, so the page can link to it.
    findings_assessments = FieldsRelatedField(many=True)
    framework = FieldsRelatedField(
        [
            "id",
            "min_score",
            "max_score",
            "implementation_groups_definition",
            "ref_id",
            "reference_controls",
        ]
    )
    selected_implementation_groups = serializers.ReadOnlyField(
        source="get_selected_implementation_groups"
    )
    progress = serializers.ReadOnlyField()
    assets = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(many=True)
    validation_flows = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "ref_id",
            "status",
            {"approver": ["id", "email", "first_name", "last_name"]},
        ],
        source="validationflow_set",
    )

    class Meta:
        model = ComplianceAssessment
        fields = "__all__"


class ComplianceAssessmentWriteSerializer(BaseModelSerializer):
    baseline = serializers.PrimaryKeyRelatedField(
        write_only=True,
        queryset=ComplianceAssessment.objects.all(),
        required=False,
        allow_null=True,
    )
    ebios_rm_studies = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=EbiosRMStudy.objects.all(),
        required=False,
        allow_null=True,
        write_only=True,
    )
    create_applied_controls_from_suggestions = serializers.BooleanField(
        write_only=True, required=False, default=False
    )

    def validate(self, attrs):
        if hasattr(self, "instance") and self.instance and self.instance.is_locked:
            # If we're unlocking (setting is_locked to False), allow the operation
            if "is_locked" in attrs and attrs["is_locked"] is False:
                return super().validate(attrs)

            # Otherwise, only allow modifying the is_locked field
            locked_fields = [field for field in attrs.keys() if field != "is_locked"]
            if locked_fields:
                raise serializers.ValidationError(
                    f"⚠️ Cannot modify the audit attributes when it is locked. Only the 'Locked' field can be modified."
                )
        return super().validate(attrs)

    def create(self, validated_data: Any):
        validated_data.pop("create_applied_controls_from_suggestions", None)
        authors_data = validated_data.get("authors", [])
        assessment = super().create(validated_data)

        self._assign_default_reviewers(assessment)

        # Send notification to newly assigned authors
        if authors_data:
            self._send_assignment_notifications(
                assessment, [user.id for user in authors_data]
            )

        # Only apply default implementation groups if none were provided by the user
        if (
            assessment.framework.implementation_groups_definition
            and not assessment.selected_implementation_groups
        ):
            default_implementation_groups = []
            for ig in assessment.framework.implementation_groups_definition:
                if ig.get("default_selected", False):
                    default_implementation_groups += [ig["ref_id"]]
            assessment.selected_implementation_groups = default_implementation_groups
            assessment.save()

        return assessment

    def _assign_default_reviewers(self, assessment):
        """Assign the current user's actor as reviewer when none were set."""
        if assessment.reviewers.exists():
            return
        request = self.context.get("request")
        if not request or not getattr(request.user, "is_authenticated", False):
            return
        try:
            actor = request.user.actor
            assessment.reviewers.add(actor)
        except Exception:
            logger.warning(
                "Could not assign default reviewer for compliance assessment %s",
                assessment.id,
            )

    def update(self, instance, validated_data):
        # Track old authors/reviewers before update
        old_author_ids = set(instance.authors.values_list("id", flat=True))
        old_reviewer_ids = set(instance.reviewers.values_list("id", flat=True))

        # Check if status is changing to deprecated
        old_status = instance.status
        new_status = validated_data.get("status", old_status)

        # Auto-lock when status changes to deprecated
        if old_status != "deprecated" and new_status == "deprecated":
            validated_data["is_locked"] = True

        updated_instance = super().update(instance, validated_data)

        # Get new authors/reviewers after update
        new_author_ids = set(updated_instance.authors.values_list("id", flat=True))
        new_reviewer_ids = set(updated_instance.reviewers.values_list("id", flat=True))

        # Send notifications only to newly assigned authors/reviewers
        newly_assigned_author_ids = new_author_ids - old_author_ids
        if newly_assigned_author_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_author_ids)
            )

        newly_assigned_reviewer_ids = new_reviewer_ids - old_reviewer_ids
        status_entering_review = new_status != old_status and new_status == "in_review"
        if newly_assigned_reviewer_ids and not status_entering_review:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_reviewer_ids)
            )

        # Ensure a reviewer exists before review-cycle emails go out
        if new_status == "in_review" and not updated_instance.reviewers.exists():
            self._assign_default_reviewers(updated_instance)
            updated_instance.refresh_from_db()

        # Send review-cycle notifications when the status transitions
        if new_status != old_status:
            self._send_status_transition_notifications(
                updated_instance, old_status, new_status
            )

        return updated_instance

    def _send_status_transition_notifications(self, assessment, old_status, new_status):
        """Notify reviewers/authors when an Audit moves through the review cycle.

        - any -> in_review    : reviewers, "awaiting your review"
        - in_review -> done   : authors, "review completed" (review passed)
        - in_review -> in_progress : authors, "rejected" (review failed)
        - any -> deprecated   : authors, "deprecated"
        """
        recipients_relation = None
        template_name = None

        if new_status == "in_review":
            recipients_relation = "reviewers"
            template_name = "audit_in_review"
        elif old_status == "in_review" and new_status == "done":
            recipients_relation = "authors"
            template_name = "audit_review_completed"
        elif old_status == "in_review" and new_status == "in_progress":
            recipients_relation = "authors"
            template_name = "audit_rejected"
        elif new_status == "deprecated":
            recipients_relation = "authors"
            template_name = "audit_deprecated"

        if not template_name:
            return

        try:
            from .tasks import send_compliance_assessment_status_notification

            emails = []
            for actor in getattr(assessment, recipients_relation).all():
                emails.extend(actor.get_emails())

            if emails:
                send_compliance_assessment_status_notification(
                    assessment.id,
                    emails,
                    template_name,
                    old_status,
                    new_status,
                )
        except Exception as e:
            logger.error(
                f"Failed to send ComplianceAssessment status notification "
                f"({template_name}): {str(e)}"
            )

    def _send_assignment_notifications(self, assessment, author_ids):
        """Send assignment notifications to the specified authors"""
        if not author_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_compliance_assessment_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=author_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_compliance_assessment_assignment_notification(
                    assessment.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send ComplianceAssessment assignment notification: {str(e)}"
            )

    class Meta:
        model = ComplianceAssessment
        fields = "__all__"


class ComplianceAssessmentImportExportSerializer(BaseModelSerializer):
    framework = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    perimeter = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = ComplianceAssessment
        fields = [
            "ref_id",
            "name",
            "version",
            "description",
            "folder",
            "perimeter",
            "eta",
            "due_date",
            "status",
            "observation",
            "framework",
            "selected_implementation_groups",
            "min_score",
            "max_score",
            "scores_definition",
            "created_at",
            "updated_at",
        ]


class RequirementAssessmentReadSerializer(BaseModelSerializer):
    class FilteredNodeSerializer(RequirementNodeReadSerializer):
        class Meta:
            model = RequirementNode
            fields = [
                "id",
                "urn",
                "annotation",
                "name",
                "description",
                "typical_evidence",
                "admin_notes",
                "ref_id",
                "associated_reference_controls",
                "associated_threats",
                "parent_requirement",
                "questions",
                "implementation_groups",
            ]

    name = serializers.CharField(source="__str__")
    description = serializers.CharField(source="get_requirement_description")
    evidences = FieldsRelatedField(many=True)
    compliance_assessment = FieldsRelatedField(
        [
            "id",
            "name",
            "is_locked",
            "min_score",
            "max_score",
            "extended_result_enabled",
            {"framework": ["implementation_groups_definition"]},
        ]
    )
    folder = FieldsRelatedField()
    perimeter = FieldsRelatedField(source="compliance_assessment.perimeter")
    assessable = serializers.BooleanField(source="requirement.assessable")
    requirement = FilteredNodeSerializer()
    security_exceptions = FieldsRelatedField(many=True)
    is_locked = serializers.BooleanField()
    applied_controls = FieldsRelatedField(many=True)
    # Reverse FK from Finding: DRF does not pick it up from Meta.
    findings = FieldsRelatedField(many=True)

    class Meta:
        model = RequirementAssessment
        fields = "__all__"


class RequirementAssessmentWriteSerializer(BaseModelSerializer):
    requirement = serializers.PrimaryKeyRelatedField(read_only=True)
    # Reverse FK from Finding: binding an existing finding to this requirement
    # assessment is done from the assessment's side, like the other pickers.
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )

    def validate(self, attrs):
        compliance_assessment = self.get_compliance_assessment()

        if compliance_assessment and compliance_assessment.is_locked:
            raise serializers.ValidationError(
                "⚠️ Cannot modify the requirement when the audit is locked."
            )

        # Validate extended_result against result
        extended_result = attrs.get("extended_result")
        if extended_result is None and self.instance:
            extended_result = self.instance.extended_result

        result = attrs.get("result")
        if result is None and self.instance:
            result = self.instance.result

        if extended_result:
            nonconformity_values = [
                RequirementAssessment.ExtendedResult.MAJOR_NONCONFORMITY,
                RequirementAssessment.ExtendedResult.MINOR_NONCONFORMITY,
            ]
            applicable_results_for_nonconformity = [
                RequirementAssessment.Result.NON_COMPLIANT,
                RequirementAssessment.Result.PARTIALLY_COMPLIANT,
            ]

            if extended_result in nonconformity_values:
                if result not in applicable_results_for_nonconformity:
                    raise serializers.ValidationError(
                        {
                            "extended_result": "Major and minor nonconformities are only applicable when result is non-compliant or partially compliant."
                        }
                    )

            if extended_result == RequirementAssessment.ExtendedResult.GOOD_PRACTICE:
                if result != RequirementAssessment.Result.COMPLIANT:
                    raise serializers.ValidationError(
                        {
                            "extended_result": "Good practice is only applicable when result is compliant."
                        }
                    )

        return super().validate(attrs)

    def validate_score(self, value):
        compliance_assessment = self.get_compliance_assessment()

        if value is not None:
            value = max(
                (
                    compliance_assessment.min_score,
                    min(value, compliance_assessment.max_score),
                )
            )
        return value

    def get_compliance_assessment(self):
        if hasattr(self, "instance") and self.instance:
            return self.instance.compliance_assessment
        try:
            compliance_assessment_id = self.context.get("request", {}).data.get(
                "compliance_assessment", {}
            )
            compliance_assessment = ComplianceAssessment.objects.get(
                id=compliance_assessment_id
            )
            return compliance_assessment
        except ComplianceAssessment.DoesNotExist:
            raise serializers.ValidationError(
                "The specified Compliance Assessment does not exist."
            )

    def _check_findings_rebind(self, instance, findings):
        """Binding or unbinding a finding edits the finding, not just the assessment.

        Runs inside update()'s transaction: the current, changed and binder rows
        are read under row locks (on PostgreSQL; SQLite has a single writer), so
        a binder locked between validation and the write is still refused and
        a finding bound meanwhile is not silently dropped. `instance.findings`
        is not used here because get_object() prefetched it before the
        transaction.
        """
        current = set(
            Finding.objects.select_for_update().filter(requirement_assessment=instance)
        )
        changed_ids = [f.id for f in current.symmetric_difference(findings)]
        if not changed_ids:
            return
        changed = list(Finding.objects.select_for_update().filter(id__in=changed_ids))
        binder_ids = {
            f.findings_assessment_id for f in changed if f.findings_assessment_id
        }
        # Lock every binder involved, not only the locked ones: an unlocked
        # binder must not get locked between this check and the write.
        locked_binders = {
            binder.id
            for binder in FindingsAssessment.objects.select_for_update().filter(
                id__in=binder_ids
            )
            if binder.is_locked
        }
        for finding in changed:
            if finding.findings_assessment_id in locked_binders:
                raise serializers.ValidationError(
                    {
                        "findings": "⚠️ Cannot bind or unbind a finding whose findings assessment is locked."
                    }
                )
            # A finding belongs to one requirement assessment. Moving it is done
            # from the finding, never as a side effect of editing another assessment.
            if (
                finding.requirement_assessment_id
                and finding.requirement_assessment_id != instance.id
            ):
                raise serializers.ValidationError(
                    {
                        "findings": "⚠️ This finding is already bound to another requirement assessment."
                    }
                )
            self._check_object_perm(finding, "change", model=Finding)

    def update(self, instance, validated_data):
        with transaction.atomic():
            findings = validated_data.pop("findings", None)
            if findings is not None:
                self._check_findings_rebind(instance, findings)

            instance = super().update(instance, validated_data)

            if findings is not None:
                # bulk=False goes through Finding.save(): updated_at moves and the
                # binder's daily metrics are refreshed, as on any finding edit.
                instance.findings.set(findings, bulk=False)

        requirement = instance.requirement

        # Safely get all choices across all questions
        choices = []
        for _, question in (
            requirement.questions.items() if requirement.questions else []
        ):
            for choice in question.get("choices", []):
                choices.append(choice)

        # Check if any choice has scoring or result logic
        has_score_or_result = any(
            choice.get("add_score") is not None
            or choice.get("compute_result") is not None
            for choice in choices
        )

        if has_score_or_result:
            instance.compute_score_and_result()

        return instance

    class Meta:
        model = RequirementAssessment
        exclude = ["created_at", "updated_at"]


class RequirementMappingSetReadSerializer(BaseModelSerializer):
    # library = FieldsRelatedField(["name", "id"])
    folder = FieldsRelatedField()
    source_framework = serializers.SerializerMethodField()
    target_framework = serializers.SerializerMethodField()
    urn = serializers.SerializerMethodField()
    frameworks_available = serializers.SerializerMethodField()

    class Meta:
        model = StoredLibrary
        fields = [
            "source_framework",
            "target_framework",
            "folder",
            "id",
            "name",
            "description",
            "ref_id",
            "urn",
            "provider",
            "builtin",
            "locale",
            "default_locale",
            "is_published",
            "translations",
            "frameworks_available",
        ]

    def get_source_framework(self, obj):
        mapping_set = obj.content.get(
            "requirement_mapping_sets", [obj.content.get("requirement_mapping_set", {})]
        )[0]
        source_urn = mapping_set.get("source_framework_urn", "")
        framework_lib = StoredLibrary.objects.filter(
            content__framework__urn=source_urn,
            content__framework__isnull=False,
            content__requirement_mapping_set__isnull=True,
            content__requirement_mapping_sets__isnull=True,
        ).first()
        if framework_lib is None:
            return {
                "str": source_urn,
                "urn": source_urn,
            }
        framework = framework_lib.content.get("framework")
        return {
            "str": framework.get("name", framework.get("urn")),
            "urn": framework.get("urn"),
        }

    def get_target_framework(self, obj):
        mapping_set = obj.content.get(
            "requirement_mapping_sets", [obj.content.get("requirement_mapping_set", {})]
        )[0]
        target_urn = mapping_set.get("target_framework_urn", "")
        framework_lib = StoredLibrary.objects.filter(
            content__framework__urn=target_urn,
            content__framework__isnull=False,
            content__requirement_mapping_set__isnull=True,
            content__requirement_mapping_sets__isnull=True,
        ).first()
        if framework_lib is None:
            return {
                "str": target_urn,
                "urn": target_urn,
            }
        framework = framework_lib.content.get("framework")
        return {
            "str": framework.get("name", framework.get("urn")),
            "urn": framework.get("urn"),
        }

    def get_urn(self, obj):
        rms = obj.content.get(
            "requirement_mapping_sets", [obj.content.get("requirement_mapping_set", {})]
        )
        return rms[0].get("urn") if rms else None

    def get_frameworks_available(self, obj):
        source = self.get_source_framework(obj)
        target = self.get_target_framework(obj)
        # When framework is not found, str equals urn
        return source["str"] != source["urn"] and target["str"] != target["urn"]


class RequirementAssessmentImportExportSerializer(BaseModelSerializer):
    requirement = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    compliance_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = RequirementAssessment
        fields = [
            "created_at",
            "updated_at",
            "eta",
            "due_date",
            "folder",
            "status",
            "result",
            "score",
            "is_scored",
            "observation",
            "compliance_assessment",
            "requirement",
            "selected",
            "mapping_inference",
            "answers",
            "evidences",
            "applied_controls",
        ]


class RequirementMappingSetWriteSerializer(RequirementMappingSetReadSerializer):
    pass


class ComputeMappingSerializer(serializers.Serializer):
    mapping_set = serializers.PrimaryKeyRelatedField(
        queryset=RequirementMappingSet.objects.all()
    )
    source_assessment = serializers.PrimaryKeyRelatedField(
        queryset=ComplianceAssessment.objects.all()
    )


class FilteringLabelReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()

    class Meta:
        model = FilteringLabel
        fields = "__all__"


class FilteringLabelWriteSerializer(BaseModelSerializer):
    class Meta:
        model = FilteringLabel
        exclude = ["folder", "is_published"]


class LibraryFilteringLabelReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()

    class Meta:
        model = LibraryFilteringLabel
        fields = "__all__"


class LibraryFilteringLabelWriteSerializer(BaseModelSerializer):
    class Meta:
        model = LibraryFilteringLabel
        exclude = ["folder", "is_published"]


class SecurityExceptionWriteSerializer(BaseModelSerializer):
    requirement_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RequirementAssessment.objects.all(), required=False
    )
    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True, queryset=AppliedControl.objects.all(), required=False
    )
    assets = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Asset.objects.all(), required=False
    )

    def create(self, validated_data: Any):
        owners_data = validated_data.get("owners", [])
        exception = super().create(validated_data)

        if owners_data:
            self._send_assignment_notifications(
                exception, [actor.id for actor in owners_data]
            )

        return exception

    def update(self, instance, validated_data):
        old_owner_ids = set(instance.owners.values_list("id", flat=True))
        old_status = instance.status

        updated_instance = super().update(instance, validated_data)

        new_owner_ids = set(updated_instance.owners.values_list("id", flat=True))
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_ids)
            )

        if (
            old_status != updated_instance.status
            and updated_instance.status == "expired"
        ):
            self._send_outcome_notification(updated_instance, updated_instance.status)

        return updated_instance

    def _send_outcome_notification(self, exception, new_status):
        """Notify owners when a security exception reaches a terminal lifecycle state."""
        try:
            from .tasks import send_security_exception_outcome_notification

            send_security_exception_outcome_notification(exception.id, new_status)
        except Exception as e:
            logger.error(
                f"Failed to send SecurityException outcome notification: {str(e)}",
                exception_id=str(exception.id),
                new_status=new_status,
            )

    def _send_assignment_notifications(self, exception, owner_ids):
        """Send assignment notifications to newly-assigned exception owners."""
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_security_exception_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_security_exception_assignment_notification(
                    exception.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send SecurityException assignment notification: {str(e)}"
            )

    class Meta:
        model = SecurityException
        fields = "__all__"


class SecurityExceptionReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    owners = FieldsRelatedField(many=True)
    approver = FieldsRelatedField()
    severity = serializers.CharField(source="get_severity_display")
    associated_objects_count = serializers.SerializerMethodField()
    assets = FieldsRelatedField(many=True)

    def get_associated_objects_count(self, obj):
        """Prefer annotated or prefetched counts to avoid extra DB queries."""
        annotated = getattr(obj, "associated_objects_count", None)
        if annotated is not None:
            return annotated
        try:
            # Uses prefetch cache when available (no extra queries)
            return (
                len(obj.assets.all())
                + len(obj.applied_controls.all())
                + len(obj.vulnerabilities.all())
                + len(obj.risk_scenarios.all())
                + len(obj.requirement_assessments.all())
            )
        except Exception:
            # Fallback: perform DB counts
            return (
                obj.assets.count()
                + obj.applied_controls.count()
                + obj.vulnerabilities.count()
                + obj.risk_scenarios.count()
                + obj.requirement_assessments.count()
            )

    class Meta:
        model = SecurityException
        fields = "__all__"


class PolicyViolationWriteSerializer(BaseModelSerializer):
    policy = serializers.PrimaryKeyRelatedField(queryset=Policy.objects.all())

    def validate_policy(self, policy):
        if policy.category != "policy":
            raise serializers.ValidationError("Selected control is not a policy.")
        return policy

    def create(self, validated_data):
        policy = validated_data["policy"]
        if "folder" not in validated_data and policy.folder_id:
            validated_data["folder"] = policy.folder
        request = self.context.get("request")
        if request and request.user.is_authenticated and "detected_by" not in validated_data:
            validated_data["detected_by"] = request.user
        return super().create(validated_data)

    class Meta:
        model = PolicyViolation
        fields = "__all__"


class PolicyViolationReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    policy = FieldsRelatedField(["id", "name", "ref_id", "str"])
    detected_by = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    severity = serializers.CharField(source="get_severity_display")

    class Meta:
        model = PolicyViolation
        fields = "__all__"


class FindingsAssessmentWriteSerializer(BaseModelSerializer):
    def validate(self, attrs):
        if hasattr(self, "instance") and self.instance and self.instance.is_locked:
            # If we're unlocking (setting is_locked to False), allow the operation
            if "is_locked" in attrs and attrs["is_locked"] is False:
                return super().validate(attrs)

            # Otherwise, only allow modifying the is_locked field
            locked_fields = [field for field in attrs.keys() if field != "is_locked"]
            if locked_fields:
                raise serializers.ValidationError(
                    f"⚠️ Cannot modify the findings assessment attributes when it is locked. Only the 'Locked' field can be modified."
                )
        return super().validate(attrs)

    def update(self, instance, validated_data):
        # Check if status is changing to deprecated
        old_status = instance.status
        new_status = validated_data.get("status", old_status)

        # Auto-lock when status changes to deprecated
        if old_status != "deprecated" and new_status == "deprecated":
            validated_data["is_locked"] = True

        return super().update(instance, validated_data)

    def create(self, validated_data):
        # A follow-up converted from a requirement gap belongs to that requirement's audit,
        # so its findings show up in the audit report.
        if (
            validated_data.get("source") == "requirement"
            and validated_data.get("source_object_id")
            and not validated_data.get("compliance_assessment")
        ):
            view_ids = RoleAssignment.get_accessible_object_ids(
                Folder.get_root_folder(), self.context["request"].user, RequirementAssessment
            )[0]
            requirement_assessment = (
                RequirementAssessment.objects.filter(
                    id=validated_data["source_object_id"], id__in=view_ids
                )
                .select_related("compliance_assessment")
                .first()
            )
            if requirement_assessment:
                validated_data["compliance_assessment"] = requirement_assessment.compliance_assessment
        return super().create(validated_data)

    class Meta:
        model = FindingsAssessment
        exclude = ["created_at", "updated_at"]


class FindingsAssessmentReadSerializer(AssessmentReadSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    owner = FieldsRelatedField(many=True)
    findings_count = serializers.IntegerField(source="findings.count")
    evidences = FieldsRelatedField(many=True)
    # The audit this binder captures findings for — the way back.
    compliance_assessment = FieldsRelatedField()
    validation_flows = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "ref_id",
            "status",
            {"approver": ["id", "email", "first_name", "last_name"]},
        ],
        source="validationflow_set",
    )

    class Meta:
        model = FindingsAssessment
        fields = "__all__"


class FindingWriteSerializer(BaseModelSerializer):
    def validate(self, attrs):
        if (
            hasattr(self, "instance")
            and self.instance
            and self.instance.findings_assessment.is_locked
        ):
            raise serializers.ValidationError(
                "⚠️ Cannot modify the finding when the findings assessment is locked."
            )
        target_assessment = attrs.get("findings_assessment")
        if target_assessment and target_assessment.is_locked:
            raise serializers.ValidationError(
                {
                    "findings_assessment": "⚠️ Cannot attach the finding to a locked findings assessment."
                }
            )
        # Same rule as the findings-binder endpoint, for direct API writes.
        target_requirement_assessment = attrs.get("requirement_assessment")
        if target_requirement_assessment and target_requirement_assessment.is_locked:
            raise serializers.ValidationError(
                {
                    "requirement_assessment": "⚠️ Cannot bind a finding to a requirement of a locked audit."
                }
            )
        return super().validate(attrs)

    class Meta:
        model = Finding
        exclude = ["created_at", "updated_at", "folder"]

    def create(self, validated_data):
        findings_assessment = validated_data.get("findings_assessment")
        if not findings_assessment:
            raise serializers.ValidationError({"findings_assessment": "mandatory"})
        validated_data["folder"] = findings_assessment.folder

        return super().create(validated_data)


class FindingReadSerializer(FindingWriteSerializer):
    path = PathField(read_only=True)
    owner = FieldsRelatedField(many=True)
    findings_assessment = FieldsRelatedField(["id", "name", "is_locked"])
    incident = FieldsRelatedField()
    vulnerabilities = FieldsRelatedField(many=True)
    reference_controls = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(many=True)
    perimeter = FieldsRelatedField(
        source="findings_assessment.perimeter", fields=["id", "name", "folder"]
    )
    folder = FieldsRelatedField()
    # No standalone page exists for requirement nodes: omit "id" so the
    # generic detail view renders plain text instead of a dead link.
    requirement_node = FieldsRelatedField(["ref_id", "name"])
    # This one does have a page — it is the way back to what raised the finding.
    requirement_assessment = FieldsRelatedField()
    severity = serializers.CharField(source="get_severity_display")
    priority = serializers.CharField(source="get_priority_display")

    class Meta:
        model = Finding
        fields = "__all__"


class QuickStartSerializer(serializers.Serializer):
    folder = serializers.UUIDField(required=False)
    audit_name = serializers.CharField()
    framework = serializers.CharField()
    create_risk_assessment = serializers.BooleanField()
    risk_assessment_name = serializers.CharField(required=False)
    risk_matrix = serializers.CharField(required=False)

    def save(self, **kwargs):
        return self.create(self.validated_data)

    def create(self, validated_data):
        folder_data = {
            "content_type": Folder.ContentType.DOMAIN,
            "name": "Starter",
        }
        folder = Folder.objects.filter(**folder_data).first()
        if not folder:
            folder_serializer = FolderWriteSerializer(
                data=folder_data, context=self.context
            )
            if not folder_serializer.is_valid(raise_exception=True):
                return None
            folder = folder_serializer.save()
            Folder.create_default_ug_and_ra(folder)

        perimeter_data = {
            "folder": folder.id,
            "name": "Starter",
        }
        perimeter = Perimeter.objects.filter(**perimeter_data).first()
        if not perimeter:
            perimeter_serializer = PerimeterWriteSerializer(
                data=perimeter_data, context=self.context
            )
            if not perimeter_serializer.is_valid(raise_exception=True):
                return None
            perimeter = perimeter_serializer.save()

        framework_value = str(validated_data["framework"])
        framework = None
        try:
            framework = Framework.objects.get(id=UUID(framework_value))
        except (ValueError, TypeError, Framework.DoesNotExist):
            framework = Framework.objects.filter(urn=framework_value).first()
        if framework is None:
            if not LoadedLibrary.objects.filter(urn=framework_value).exists():
                framework_stored_lib = StoredLibrary.objects.filter(
                    urn=framework_value
                ).first()
                if framework_stored_lib is None:
                    raise serializers.ValidationError(
                        {"framework": "Selected framework was not found"}
                    )
                try:
                    framework_stored_lib.load()
                except Exception as e:
                    logger.error(e)
                    raise serializers.ValidationError(
                        {"error": "Could not load the selected framework library"}
                    )
            framework_lib = LoadedLibrary.objects.get(urn=framework_value)
            framework = Framework.objects.get(library=framework_lib)
        compliance_assessment_data = {
            "folder": folder.id,
            "perimeter": perimeter.id,
            "framework": framework.id,
            "name": validated_data["audit_name"],
        }
        compliance_asssessment_serializer = ComplianceAssessmentWriteSerializer(
            data=compliance_assessment_data, context=self.context
        )
        if not compliance_asssessment_serializer.is_valid(raise_exception=True):
            return None
        audit = compliance_asssessment_serializer.save()
        compliance_asssessment_serializer._assign_default_reviewers(audit)
        audit.create_requirement_assessments()

        created_objects = {
            "folder": FolderReadSerializer(folder).data,
            "perimeter": PerimeterReadSerializer(perimeter).data,
            "complianceassessment": ComplianceAssessmentReadSerializer(audit).data,
        }

        if not validated_data["create_risk_assessment"]:
            return created_objects

        matrix_lib_urn = validated_data.get("risk_matrix")
        if not matrix_lib_urn:
            raise serializers.ValidationError(
                {"risk_matrix": "Risk matrix is required when creating a risk assessment"}
            )
        if not LoadedLibrary.objects.filter(urn=matrix_lib_urn).exists():
            matrix_stored_lib = StoredLibrary.objects.get(urn=matrix_lib_urn)
            try:
                matrix_stored_lib.load()
            except Exception as e:
                logger.error(e)
                raise serializers.ValidationError(
                    {"error": "Could not load the selected risk matrix library"}
                )
        matrix_lib = LoadedLibrary.objects.get(urn=matrix_lib_urn)
        matrix = RiskMatrix.objects.get(library=matrix_lib)

        risk_assessment_data = {
            "folder": folder.id,
            "perimeter": perimeter.id,
            "risk_matrix": matrix.id,
            "name": validated_data["risk_assessment_name"],
        }
        risk_asssessment_serializer = RiskAssessmentWriteSerializer(
            data=risk_assessment_data, context=self.context
        )
        if not risk_asssessment_serializer.is_valid(raise_exception=True):
            return created_objects
        risk_assessment = risk_asssessment_serializer.save()
        created_objects["riskassessment"] = RiskAssessmentReadSerializer(
            risk_assessment
        ).data

        return created_objects


class TimelineEntryWriteSerializer(BaseModelSerializer):
    class Meta:
        model = TimelineEntry
        exclude = ["created_at", "updated_at"]


class TimelineEntryReadSerializer(TimelineEntryWriteSerializer):
    path = PathField(read_only=True)
    str = serializers.CharField(source="__str__", read_only=True)
    author = FieldsRelatedField()
    folder = FieldsRelatedField()
    incident = FieldsRelatedField()
    evidences = FieldsRelatedField(many=True)

    class Meta:
        model = TimelineEntry
        exclude = []


class IncidentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Incident
        exclude = ["created_at", "updated_at"]

    def create(self, validated_data):
        instance = super().create(validated_data)
        self._send_assignment_notifications(
            instance, list(instance.owners.values_list("id", flat=True))
        )
        return instance

    def update(self, instance, validated_data):
        old_owner_ids = set(instance.owners.values_list("id", flat=True))
        instance = super().update(instance, validated_data)
        new_owner_ids = set(instance.owners.values_list("id", flat=True))
        # Only owners added by this change are notified.
        self._send_assignment_notifications(
            instance, list(new_owner_ids - old_owner_ids)
        )
        return instance

    def _send_assignment_notifications(self, incident, owner_ids):
        """Email newly-assigned incident owners (users, or every member of a team)."""
        if not owner_ids:
            return
        try:
            from core.models import Actor
            from .tasks import send_incident_assignment_notification

            emails = []
            for actor in Actor.objects.filter(id__in=owner_ids):
                emails.extend(actor.get_emails())
            if emails:
                send_incident_assignment_notification(
                    incident.id, list(dict.fromkeys(emails))
                )
        except Exception as e:
            logger.error(f"Failed to send Incident assignment notification: {str(e)}")


class IncidentReadSerializer(IncidentWriteSerializer):
    path = PathField(read_only=True)
    threats = FieldsRelatedField(many=True)
    owners = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    qualifications = FieldsRelatedField(many=True)
    entities = FieldsRelatedField(many=True)
    risk_scenarios = FieldsRelatedField(many=True)
    severity = serializers.CharField(source="get_severity_display", read_only=True)
    status = serializers.CharField(source="get_status_display", read_only=True)
    detection = serializers.CharField(source="get_detection_display", read_only=True)
    folder = FieldsRelatedField()

    class Meta:
        model = Incident
        fields = "__all__"

    def get_timeline_entries(self, obj):
        """Returns a serialized list of timeline entries related to the incident."""
        return TimelineEntryReadSerializer(obj.timeline_entries.all(), many=True).data


class TaskTemplateReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    evidences = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    compliance_assessments = FieldsRelatedField(many=True)
    risk_assessments = FieldsRelatedField(many=True)
    assigned_to = FieldsRelatedField(many=True)
    findings_assessment = FieldsRelatedField(many=True)
    incidents = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(many=True)

    next_occurrence = serializers.ReadOnlyField(source="get_next_occurrence")
    last_occurrence_status = serializers.ReadOnlyField(
        source="get_last_occurrence_status"
    )
    next_occurrence_status = serializers.ReadOnlyField(
        source="get_next_occurrence_status"
    )

    # Expose task_node fields directly
    status = serializers.SerializerMethodField()
    observation = serializers.SerializerMethodField()

    class Meta:
        model = TaskTemplate
        exclude = ["schedule"]

    def get_task_node(self, obj):
        """
        Helper to fetch the related TaskNode for non-recurrent templates.
        """
        if obj.is_recurrent:
            return None
        return TaskNode.objects.filter(task_template=obj).order_by("due_date").first()

    def get_status(self, obj):
        task_node = self.get_task_node(obj)
        return task_node.status if task_node else None

    def get_observation(self, obj):
        task_node = self.get_task_node(obj)
        return task_node.observation if task_node else ""


class TaskTemplateWriteSerializer(BaseModelSerializer):
    status = serializers.CharField(required=False)
    observation = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    # The form sends an empty source as null; store it as blank like the model default.
    source = serializers.ChoiceField(
        choices=TaskTemplate._meta.get_field("source").choices,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    def validate_source(self, value):
        return value or ""

    class Meta:
        model = TaskTemplate
        fields = "__all__"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not instance.is_recurrent:
            task_node = (
                TaskNode.objects.filter(task_template=instance)
                .order_by("due_date")
                .first()
            )
            if task_node:
                data["status"] = task_node.status
                data["observation"] = task_node.observation
            else:
                data["status"] = None
                data["observation"] = ""
        return data

    def create(self, validated_data):
        assigned_to_data = validated_data.get("assigned_to", [])
        tasknode_data = self._extract_tasknode_fields(validated_data)
        instance = super().create(validated_data)
        self._sync_task_node(instance, tasknode_data, False, False)

        # Send notification to newly assigned users
        if assigned_to_data:
            self._send_assignment_notifications(
                instance, [actor.id for actor in assigned_to_data]
            )

        return instance

    def update(self, instance, validated_data):
        # Track old assigned users before update
        old_assigned_ids = set(instance.assigned_to.values_list("id", flat=True))

        # Track old folder before update
        old_folder_id = instance.folder_id

        was_recurrent = instance.is_recurrent  # Store the previous state
        tasknode_data = self._extract_tasknode_fields(validated_data)
        instance = super().update(instance, validated_data)
        now_recurrent = instance.is_recurrent
        self._sync_task_node(instance, tasknode_data, was_recurrent, now_recurrent)

        # Update all TaskNodes' folder if the TaskTemplate's folder changed
        if old_folder_id != instance.folder_id:
            TaskNode.objects.filter(task_template=instance).update(
                folder=instance.folder
            )

        # Get new assigned users after update
        new_assigned_ids = set(instance.assigned_to.values_list("id", flat=True))

        # Send notifications only to newly assigned users
        newly_assigned_ids = new_assigned_ids - old_assigned_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(instance, list(newly_assigned_ids))

        return instance

    def _send_assignment_notifications(self, task_template, actor_ids):
        """Send assignment notifications to the specified actors"""
        if not actor_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_task_template_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=actor_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_task_template_assignment_notification(
                    task_template.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send TaskTemplate assignment notification: {str(e)}"
            )

    def _extract_tasknode_fields(self, validated_data):
        """
        Separate the TaskNode-specific fields from validated_data.
        """
        return {
            "status": validated_data.pop("status", None),
            "observation": validated_data.pop("observation", None),
        }

    def _sync_task_node(
        self, task_template, tasknode_data, was_recurrent, now_recurrent
    ):
        """
        Synchronize or create the TaskNode linked to a non-recurrent TaskTemplate.
        """
        if now_recurrent:
            return  # Only sync for non-recurrent templates

        task_nodes = TaskNode.objects.filter(task_template=task_template)
        if was_recurrent:
            # Was recurrent, now non-recurrent: must clean
            task_nodes.delete()
            task_node = TaskNode.objects.create(
                task_template=task_template,
                due_date=task_template.task_date,
                folder=task_template.folder,
            )
        else:
            # Was already non-recurrent: reuse if possible
            if task_nodes.count() == 1:
                task_node = task_nodes.first()
            else:
                task_nodes.delete()
                task_node = TaskNode.objects.create(
                    task_template=task_template,
                    due_date=task_template.task_date,
                    folder=task_template.folder,
                )

        task_node.to_delete = False
        task_node.due_date = task_template.task_date
        if tasknode_data.get("status") is not None:
            task_node.status = tasknode_data["status"]
        if tasknode_data.get("observation") is not None:
            task_node.observation = tasknode_data["observation"]
        task_node.save()


class TaskNodeReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    task_template = FieldsRelatedField(["folder", "id"])
    folder = FieldsRelatedField()
    name = serializers.SerializerMethodField()
    assigned_to = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(["folder", "id"], many=True)
    is_recurrent = serializers.BooleanField(source="task_template.is_recurrent")
    expected_evidence = FieldsRelatedField(["folder", "id"], many=True)
    evidence_reviewed = serializers.SerializerMethodField()
    evidence_revisions_map = serializers.SerializerMethodField()
    applied_controls = FieldsRelatedField(["folder", "id"], many=True)
    compliance_assessments = FieldsRelatedField(["folder", "id"], many=True)
    assets = FieldsRelatedField(["folder", "id"], many=True)
    risk_assessments = FieldsRelatedField(["folder", "id"], many=True)
    findings_assessment = FieldsRelatedField(["folder", "id"], many=True)
    incidents = FieldsRelatedField(["folder", "id"], many=True)

    def get_name(self, obj):
        return obj.task_template.name if obj.task_template else ""

    def get_evidence_reviewed(self, obj):
        evidence_reviewed = []
        for evidence in obj.expected_evidence:
            last_revision = evidence.last_revision
            if last_revision and last_revision.task_node == obj:
                evidence_reviewed.append(evidence.id)
        return evidence_reviewed

    def get_evidence_revisions_map(self, obj):
        """Returns a mapping of evidence ID to revision ID for this task node"""
        from core.models import EvidenceRevision

        evidence_revisions = {}
        for evidence in obj.expected_evidence:
            # Find revisions for this evidence that belong to this task node
            revision = EvidenceRevision.objects.filter(
                evidence=evidence, task_node=obj
            ).first()
            if revision:
                evidence_revisions[str(evidence.id)] = str(revision.id)
        return evidence_revisions

    class Meta:
        model = TaskNode
        exclude = ["to_delete"]


class TaskNodeWriteSerializer(BaseModelSerializer):
    class Meta:
        model = TaskNode
        exclude = ["task_template", "evidences"]
        # Set only by the review action (incident owners), never by the assignee.
        read_only_fields = [
            "review_status",
            "review_comment",
            "reviewed_by",
            "reviewed_at",
        ]


class TerminologyReadSerializer(BaseModelSerializer):
    field_path = serializers.CharField(source="get_field_path_display", read_only=True)
    translated_name = serializers.CharField(source="get_name_translated")

    class Meta:
        model = Terminology
        exclude = ["folder"]


class TerminologyWriteSerializer(BaseModelSerializer):
    builtin = serializers.BooleanField(read_only=True)

    class Meta:
        model = Terminology
        exclude = ["folder", "is_published"]


class ValidationFlowWriteSerializer(BaseModelSerializer):
    ref_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    event_notes = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, write_only=True
    )

    def create(self, validated_data: dict) -> ValidationFlow:
        """
        Override create to automatically set the requester to the current user
        and create initial submission event.
        """
        from core.models import FlowEvent

        request_user = self.context["request"].user
        validated_data["requester"] = request_user

        # Extract event_notes (if provided) or use request_notes for initial event
        event_notes = validated_data.pop("event_notes", None)
        if not event_notes:
            event_notes = validated_data.get("request_notes", None)

        # Create the validation flow
        instance = super().create(validated_data)

        # Create initial submission event
        FlowEvent.objects.create(
            validation_flow=instance,
            event_type=instance.status,
            event_actor=request_user,
            event_notes=event_notes,
            folder=instance.folder,
        )

        # Send notification to approver (best-effort only, don't break creation)
        try:
            from core.tasks import send_validation_flow_created_notification

            send_validation_flow_created_notification(instance)
        except Exception as e:
            logger.error(
                "Failed to send validation flow creation notification",
                validation_flow_id=instance.id,
                ref_id=instance.ref_id,
            )

        return instance

    def update(self, instance: ValidationFlow, validated_data: dict) -> ValidationFlow:
        """
        Override update to ensure proper permissions for status transitions:
        - Approver can modify status when status is 'submitted' or 'accepted'
        - Requester can modify status when status is 'change_requested'
        - Creates FlowEvent for each status transition
        """
        from core.models import FlowEvent

        request_user = self.context["request"].user

        # Check if status is being modified
        if "status" in validated_data:
            new_status = validated_data["status"]
            current_status = instance.status

            # Define who can modify based on current status
            if current_status in ["submitted", "accepted"]:
                # For submitted status: approver can do any action, requester can only drop
                if current_status == "submitted" and new_status == "dropped":
                    # Allow requester to drop their own request
                    if (
                        instance.requester != request_user
                        and instance.approver != request_user
                    ):
                        raise PermissionDenied(
                            {
                                "error": "Only the requester or approver can drop this validation"
                            }
                        )
                else:
                    # Only approver can change status from submitted or accepted (for other actions)
                    if instance.approver != request_user:
                        raise PermissionDenied(
                            {
                                "error": "Only the assigned approver can modify this validation"
                            }
                        )
            elif current_status == "change_requested":
                # Only requester can change status from change_requested
                if instance.requester != request_user:
                    raise PermissionDenied(
                        {
                            "error": "Only the requester can resubmit or drop this validation"
                        }
                    )
            else:
                # Terminal states (rejected, revoked, dropped, expired) cannot be modified
                raise PermissionDenied(
                    {
                        "error": "This validation is in a terminal state and cannot be modified"
                    }
                )

            # Extract event notes from validated_data (passed from actions)
            event_notes = validated_data.pop("event_notes", None)

            # Update the instance
            updated_instance = super().update(instance, validated_data)

            # Create FlowEvent after successful status transition
            FlowEvent.objects.create(
                validation_flow=updated_instance,
                event_type=updated_instance.status,
                event_actor=request_user,
                event_notes=event_notes,
                folder=updated_instance.folder,
            )

            # Auto-lock/unlock associated objects based on status transitions
            self._manage_associated_objects_lock(
                updated_instance, current_status, new_status
            )

            # Notify the requester when someone else updates the validation
            # (accepted / rejected / change_requested / dropped / revoked).
            # Skip when the requester drops their own request — they already
            # know; approver-initiated drops still email with events history.
            if current_status != new_status and not (
                updated_instance.requester == request_user
                and new_status == "dropped"
            ):
                self._send_outcome_notification(
                    updated_instance, new_status, request_user, event_notes
                )

            return updated_instance

        return super().update(instance, validated_data)

    def _send_outcome_notification(
        self, validation_flow, new_status, decider_user, event_notes
    ):
        """Fire-and-forget outcome email to the requester.

        Wrapped in try/except so a notification problem never breaks the
        status transition the user is performing, mirroring the pattern
        used in `create()` for the initial approver email.
        """
        try:
            from core.tasks import send_validation_outcome_notification

            send_validation_outcome_notification(
                validation_flow.id,
                new_status,
                decider_user_id=decider_user.id if decider_user else None,
                event_notes=event_notes or "",
            )
        except Exception:
            logger.error(
                "Failed to send validation outcome notification",
                validation_flow_id=str(validation_flow.id),
                ref_id=validation_flow.ref_id,
                new_status=new_status,
            )

    def _manage_associated_objects_lock(
        self, validation_flow, old_status: str, new_status: str
    ):
        """
        Automatically lock/unlock associated objects based on validation status.
        - Lock when status becomes 'accepted'
        """
        # Only act on specific transitions
        should_lock = new_status == "accepted"
        # should_unlock = old_status == "accepted" and new_status == "revoked"
        #
        # if not (should_lock or should_unlock):
        #     return

        if not should_lock:
            return
        lock_value = should_lock

        # Get all assessment model fields
        assessment_fields = [
            "compliance_assessments",
            "risk_assessments",
            "business_impact_analysis",
            "findings_assessments",
        ]

        for field_name in assessment_fields:
            related_manager = getattr(validation_flow, field_name)
            if related_manager.exists():
                related_manager.update(is_locked=lock_value)
                logger.info(
                    f"{'Locked' if lock_value else 'Unlocked'} {related_manager.count()} "
                    f"{field_name} for validation flow {validation_flow.ref_id}"
                )

    class Meta:
        model = ValidationFlow
        fields = "__all__"
        read_only_fields = ["requester"]


class FlowEventSerializer(BaseModelSerializer):
    event_actor = FieldsRelatedField(["id", "email", "first_name", "last_name"])

    class Meta:
        model = FlowEvent
        fields = ["id", "event_type", "event_actor", "event_notes", "created_at"]


class ValidationFlowReadSerializer(BaseModelSerializer):
    str = serializers.CharField(source="__str__", read_only=True)
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    compliance_assessments = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "status",
            "updated_at",
            {"perimeter": ["id", {"folder": ["id"]}]},
        ],
    )
    risk_assessments = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "status",
            "updated_at",
            {"perimeter": ["id", {"folder": ["id"]}]},
        ],
    )
    business_impact_analysis = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "status",
            "updated_at",
            {"perimeter": ["id", {"folder": ["id"]}]},
        ],
    )
    crq_studies = FieldsRelatedField(many=True)
    ebios_studies = FieldsRelatedField(many=True)
    entity_assessments = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "status",
            "updated_at",
            {"perimeter": ["id", {"folder": ["id"]}]},
        ],
    )
    findings_assessments = FieldsRelatedField(
        many=True,
        fields=[
            "id",
            "status",
            "updated_at",
            {"perimeter": ["id", {"folder": ["id"]}]},
        ],
    )
    evidences = FieldsRelatedField(many=True)
    security_exceptions = FieldsRelatedField(many=True)
    policies = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    task_templates = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(many=True)
    requester = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    approver = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    linked_models = serializers.ListField(read_only=True)
    events = FlowEventSerializer(many=True, read_only=True)

    class Meta:
        model = ValidationFlow
        fields = "__all__"


class ComplianceAssessmentEvidenceSerializer(BaseModelSerializer):
    """Serializer for evidences in the context of compliance assessments"""

    folder = FieldsRelatedField()
    status = serializers.CharField(source="get_status_display")
    owner = FieldsRelatedField(many=True)
    size = serializers.CharField(source="get_size")
    last_update = serializers.DateTimeField(source="updated_at")
    requirement_assessments = serializers.SerializerMethodField()

    def get_requirement_assessments(self, obj):
        pk = self.context.get("pk")
        if pk is None:
            return {"direct_links": [], "indirect_links": []}

        # Get requirement assessments for this compliance assessment
        requirement_assessments = RequirementAssessment.objects.filter(
            compliance_assessment=pk
        ).prefetch_related("applied_controls")

        direct_links = []
        indirect_links = []

        # Direct links - evidence is directly linked to requirement assessment
        for req_assessment in requirement_assessments:
            if obj in req_assessment.evidences.all():
                direct_links.append(
                    {
                        "requirement_assessment_id": str(req_assessment.id),
                        "requirement_assessment_name": str(
                            req_assessment.requirement.safe_display_str
                        ),
                    }
                )

        # Indirect links - evidence is linked through applied controls
        for req_assessment in requirement_assessments:
            for applied_control in req_assessment.applied_controls.all():
                if obj in applied_control.evidences.all():
                    indirect_links.append(
                        {
                            "requirement_assessment_id": str(req_assessment.id),
                            "requirement_assessment_name": str(
                                req_assessment.requirement.safe_display_str
                            ),
                            "applied_control_id": str(applied_control.id),
                            "applied_control_name": applied_control.name,
                        }
                    )

        # Return a simplified format similar to action-plan
        all_links = []

        # Add direct links
        for link in direct_links:
            all_links.append(
                {
                    "str": link["requirement_assessment_name"],
                    "id": link["requirement_assessment_id"],
                }
            )

        # Add indirect links
        for link in indirect_links:
            all_links.append(
                {
                    "str": f"{link['requirement_assessment_name']} (via {link['applied_control_name'][:15]}...)",
                    "id": link["requirement_assessment_id"],
                }
            )

        return all_links

    class Meta:
        model = Evidence
        fields = [
            "id",
            "name",
            "status",
            "last_update",
            "expiry_date",
            "owner",
            "folder",
            "size",
            "requirement_assessments",
        ]


class OrganizationContextReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()

    class Meta:
        model = OrganizationContext
        fields = "__all__"


class OrganizationContextWriteSerializer(BaseModelSerializer):
    class Meta:
        model = OrganizationContext
        fields = "__all__"


class ClassificationLevelReadSerializer(BaseModelSerializer):
    object_classification = FieldsRelatedField()
    label = serializers.ReadOnlyField()

    class Meta:
        model = ClassificationLevel
        exclude = ["folder"]


class ClassificationLevelWriteSerializer(BaseModelSerializer):
    BUILTIN_EDITABLE_FIELDS = {"is_visible"}
    builtin = serializers.BooleanField(read_only=True)

    class Meta:
        model = ClassificationLevel
        exclude = ["folder"]


class ObjectClassificationReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    levels = ClassificationLevelReadSerializer(many=True, read_only=True)

    class Meta:
        model = ObjectClassification
        fields = "__all__"


class ObjectClassificationWriteSerializer(BaseModelSerializer):
    BUILTIN_EDITABLE_FIELDS = {"is_visible"}
    builtin = serializers.BooleanField(read_only=True)

    class Meta:
        model = ObjectClassification
        exclude = ["folder"]
