# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.utils import timezone
from django.core.validators import URLValidator
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

# Third Party imports
from rest_framework import serializers

# Fork (see FORK.md row 248): JSON fields check nesting before decoding.
from plane.utils.serializer_fields import DepthLimitedJSONField

# Module imports
from .base import BaseSerializer, DynamicBaseSerializer
from .user import UserLiteSerializer
from .state import StateLiteSerializer
from .project import ProjectLiteSerializer
from .workspace import WorkspaceLiteSerializer
from plane.db.models import (
    User,
    Issue,
    IssueActivity,
    IssueComment,
    ProjectUserProperty,
    IssueAssignee,
    IssueSubscriber,
    IssueLabel,
    Label,
    CycleIssue,
    Cycle,
    Module,
    ModuleIssue,
    IssueLink,
    FileAsset,
    IssueReaction,
    CommentReaction,
    IssueVote,
    IssueRelation,
    IssueSequence,
    State,
    IssueVersion,
    IssueDescriptionVersion,
    ProjectMember,
    EstimatePoint,
    IssueType,
    StateGroup,
)
from plane.ext.models import WorkshopChecklistTemplate
from plane.ext.services import (
    WorkItemInvariantError,
    configured_default_issue_type,
    project_default_issue_type,
    validate_work_item_assignment,
    validate_workshop_rules,
)
from plane.ext.services.sub_item_copy import copy_sub_items
from plane.ext.services.workshop_checklist import (
    DEFAULT_TEMPLATE,
    apply_default_checklist,
    chosen_checklist_template,
    mark_due_dates_manual,
)
from plane.ext.services.workshop_properties import trainers_named_in
from plane.ext.services.property_values import (
    PropertyValuesError,
    replace_property_values,
    resolve_property_value_rows,
    writable_properties,
)
from plane.utils.file_asset_metadata import PublicStorageMetadataField
from plane.utils.content_validator import (
    validate_html_content,
    validate_binary_data,
    REACTION_ERROR,
    is_valid_reaction,
)


def _in_triage(state):
    # Fork (see FORK.md): an intake item awaiting triage.
    return state is not None and state.group == StateGroup.TRIAGE.value


class IssueFlatSerializer(BaseSerializer):
    ## Contain only flat fields

    class Meta:
        model = Issue
        fields = [
            "id",
            "name",
            "description_json",
            "description_html",
            "priority",
            "start_date",
            "target_date",
            "sequence_id",
            "sort_order",
            "is_draft",
        ]


class IssueHistoryItemSerializer(BaseSerializer):
    # Fork (see FORK.md): the work item embedded in every history row and comment.
    # Without its description, which each row would repeat; the notification task reads the id.

    class Meta:
        model = Issue
        fields = [
            "id",
            "name",
            "priority",
            "start_date",
            "target_date",
            "sequence_id",
            "sort_order",
            "is_draft",
        ]


class IssueProjectLiteSerializer(BaseSerializer):
    project_detail = ProjectLiteSerializer(source="project", read_only=True)

    class Meta:
        model = Issue
        fields = ["id", "project_detail", "name", "sequence_id"]
        read_only_fields = fields


##TODO: Find a better way to write this serializer
## Find a better approach to save manytomany?
class IssueCreateSerializer(BaseSerializer):
    # ids
    state_id = serializers.PrimaryKeyRelatedField(
        source="state", queryset=State.all_state_objects.all(), required=False, allow_null=True
    )
    parent_id = serializers.PrimaryKeyRelatedField(
        source="parent", queryset=Issue.objects.all(), required=False, allow_null=True
    )
    type_id = serializers.PrimaryKeyRelatedField(
        source="type", queryset=IssueType.objects.all(), required=False, allow_null=False
    )
    label_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=Label.objects.all()),
        write_only=True,
        required=False,
    )
    assignee_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=User.objects.all()),
        write_only=True,
        required=False,
    )
    project_id = serializers.UUIDField(source="project.id", read_only=True)
    workspace_id = serializers.UUIDField(source="workspace.id", read_only=True)

    # What create() copied for ``copy_sub_items_from``, for the view to announce.
    copied_sub_items = None
    # What apply_default_checklist did for a new Workshop, and the assignees it got from its trainers.
    applied_checklist = None
    assigned_trainer_ids = None

    class Meta:
        model = Issue
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "completed_at",
            "state",
            "parent",
            "type",
            "deleted_at",
            "archived_at",
            "sequence_id",
        ]

    def get_fields(self):
        fields = super().get_fields()
        # is_draft is set when a work item is created, not changed afterwards.
        if self.instance is not None:
            fields["is_draft"].read_only = True
        # Fork (see FORK.md): custom property values written with the work item,
        # so it is never committed without its required values. Only endpoints
        # that allow nothing below a project MEMBER opt in, by naming the actor;
        # everywhere else the key is ignored, as it always was.
        if self.instance is None and self.context.get("property_values_actor") is not None:
            fields["property_values"] = DepthLimitedJSONField(write_only=True, required=False)
        # Fork (see FORK.md): the work item whose sub-work items the new one
        # starts with. Opted into the same way, by naming the actor.
        if self.instance is None and self.context.get("sub_items_actor") is not None:
            fields["copy_sub_items_from"] = serializers.UUIDField(write_only=True, required=False, allow_null=True)
        # Fork (see FORK.md): the checklist a work item that becomes a Workshop
        # starts with; null for none. Without the key it is the default one.
        if self.context.get("accepts_checklist_choice"):
            fields["checklist_template_id"] = serializers.UUIDField(write_only=True, required=False, allow_null=True)
        return fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        assignee_ids = self.initial_data.get("assignee_ids")
        data["assignee_ids"] = assignee_ids if assignee_ids else []
        label_ids = self.initial_data.get("label_ids")
        data["label_ids"] = label_ids if label_ids else []
        return data

    def validate(self, attrs):
        allow_triage = self.context.get("allow_triage_state", False)
        state_manager = State.triage_objects if allow_triage else State.objects

        if (
            attrs.get("start_date", None) is not None
            and attrs.get("target_date", None) is not None
            and attrs.get("start_date", None) > attrs.get("target_date", None)
        ):
            raise serializers.ValidationError("Start date cannot exceed target date")

        # Validate description content for security
        if "description_html" in attrs and attrs["description_html"]:
            is_valid, error_msg, sanitized_html = validate_html_content(attrs["description_html"])
            if not is_valid:
                raise serializers.ValidationError({"error": "html content is not valid"})
            # Update the attrs with sanitized HTML if available
            if sanitized_html is not None:
                attrs["description_html"] = sanitized_html

        if "description_binary" in attrs and attrs["description_binary"]:
            is_valid, error_msg = validate_binary_data(attrs["description_binary"])
            if not is_valid:
                raise serializers.ValidationError({"description_binary": "Invalid binary data"})

        # Validate assignees are from project
        if attrs.get("assignee_ids", []):
            attrs["assignee_ids"] = ProjectMember.objects.filter(
                project_id=self.context["project_id"],
                role__gte=15,
                is_active=True,
                member_id__in=attrs["assignee_ids"],
            ).values_list("member_id", flat=True)

        # Validate labels are from project
        if attrs.get("label_ids"):
            label_ids = [label.id for label in attrs["label_ids"]]
            attrs["label_ids"] = list(
                Label.objects.filter(
                    project_id=self.context.get("project_id"),
                    id__in=label_ids,
                ).values_list("id", flat=True)
            )

        # Check state is from the project only else raise validation error
        if (
            attrs.get("state")
            and not state_manager.filter(
                project_id=self.context.get("project_id"),
                pk=attrs.get("state").id,
            ).exists()
        ):
            raise serializers.ValidationError("State is not valid please pass a valid state_id")

        # The type a new work item will have is settled before any check that
        # depends on it: the one the endpoint fixes, else the one asked for, else
        # the project's default. Checking against "no type" and applying the
        # default afterwards would let a default Epic type take a parent.
        # Validation writes nothing: when the project has no default type linked
        # yet, create() provisions the system types and uses Task, which is never
        # an epic, so checking against no type here gives the same answer.
        effective_type = attrs.get("type", getattr(self.instance, "type", None))
        if self.instance is None:
            forced_type = self.context.get("issue_type")
            if forced_type is not None:
                effective_type = forced_type
            elif effective_type is None and self.context.get("project_id") is not None:
                effective_type = configured_default_issue_type(self.context.get("project_id"))
            if effective_type is not None:
                attrs["type"] = effective_type
        effective_parent = attrs.get("parent", getattr(self.instance, "parent", None))
        try:
            scoped_parent = validate_work_item_assignment(
                project_id=self.context.get("project_id"),
                workspace_id=self.context.get("workspace_id"),
                issue_type=effective_type,
                parent=effective_parent,
                issue_id=self.instance.pk if self.instance else None,
            )
        except WorkItemInvariantError as exc:
            raise serializers.ValidationError({exc.field: exc.message}) from exc
        if "parent" in attrs:
            attrs["parent"] = scoped_parent

        if "checklist_template_id" in attrs:
            attrs["checklist_template"] = self._chosen_template(attrs.pop("checklist_template_id"), effective_type)

        # Fork (see FORK.md): naming a trainer assigns them, so a Workshop with
        # only its trainers filled in has the assignees the rules ask for.
        if self.instance is None and not attrs.get("assignee_ids"):
            named = trainers_named_in(attrs.get("property_values"), effective_type, self.context.get("project_id"))
            if named:
                attrs["assignee_ids"] = self.assigned_trainer_ids = named

        # Fork (see FORK.md): the Workshop rules, shared with the public API.
        try:
            validate_workshop_rules(
                instance=self.instance,
                issue_type=effective_type,
                assignee_ids=attrs["assignee_ids"] if "assignee_ids" in attrs else None,
                workspace_id=self.context.get("workspace_id"),
                in_triage=_in_triage(attrs.get("state", getattr(self.instance, "state", None))),
            )
        except WorkItemInvariantError as exc:
            raise serializers.ValidationError({exc.field: exc.message}) from exc

        if (
            attrs.get("estimate_point")
            and not EstimatePoint.objects.filter(
                project_id=self.context.get("project_id"),
                pk=attrs.get("estimate_point").id,
            ).exists()
        ):
            raise serializers.ValidationError("Estimate point is not valid please pass a valid estimate_point_id")

        # property_values is checked in create(), inside the transaction that
        # writes it, against the type the work item is actually given.
        return attrs

    def _chosen_template(self, template_id, issue_type):
        """The checklist template asked for, None for none; refused unless a Workshop comes out of this."""
        becomes_workshop = (
            issue_type is not None
            and issue_type.system_key == IssueType.SystemKey.WORKSHOP
            and (self.instance is None or self.instance.type_id != issue_type.pk)
        )
        if template_id is not None and not becomes_workshop:
            raise serializers.ValidationError(
                {"checklist_template_id": "A checklist can be chosen only for a work item that becomes a Workshop."}
            )
        try:
            return chosen_checklist_template(self.context.get("workspace_id"), template_id)
        except WorkshopChecklistTemplate.DoesNotExist as exc:
            raise serializers.ValidationError(
                {"checklist_template_id": "This checklist template does not exist."}
            ) from exc

    def _resolve_property_values(self, payload, issue_type):
        """Check the inline bundle with the property-values endpoint's rules.

        Runs inside create()'s transaction, so the properties, options and
        members it reads are the ones the rows are written against. A refusal
        is a serializer error (400) and rolls the work item back.
        """
        writable = writable_properties(
            workspace_id=self.context.get("workspace_id"),
            project_id=self.context.get("project_id"),
            issue_type_id=issue_type.id if issue_type is not None else None,
        )
        try:
            return resolve_property_value_rows(payload, writable, self.context.get("project_id"))
        except PropertyValuesError as exc:
            raise serializers.ValidationError({"property_values": [exc.message]}) from exc
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"property_values": exc.detail}) from exc

    def create(self, validated_data):
        # The work item, its assignees, labels and custom property values are
        # committed together: a failure in any of them leaves no work item.
        with transaction.atomic():
            return self._create(validated_data)

    def _create(self, validated_data):
        assignees = validated_data.pop("assignee_ids", None)
        labels = validated_data.pop("label_ids", None)
        property_values = validated_data.pop("property_values", None)
        copy_sub_items_from = validated_data.pop("copy_sub_items_from", None)
        checklist_template = validated_data.pop("checklist_template", DEFAULT_TEMPLATE)

        project_id = self.context["project_id"]
        workspace_id = self.context["workspace_id"]
        default_assignee_id = self.context["default_assignee_id"]

        # Create Issue
        if "state" not in validated_data:
            default_state = State.objects.filter(project_id=project_id, default=True).first()
            if default_state is not None:
                validated_data["state"] = default_state
        if "type" not in validated_data:
            # No default type was linked when validating: provision the system
            # types now, inside this transaction, and take the Task type.
            default_type = project_default_issue_type(project_id)
            if default_type is not None:
                validated_data["type"] = default_type

        # The type is final now. The project's default may have changed since
        # validate() ran, or been provisioned just above, so the type rules are
        # checked again against the type the work item is actually given, read
        # afresh: the instance validate() saw may be stale.
        if validated_data.get("type") is not None:
            current_type = IssueType.objects.filter(pk=validated_data["type"].pk).first()
            if current_type is None:
                raise serializers.ValidationError({"type_id": "Work item type is not active for this project"})
            validated_data["type"] = current_type
        try:
            validate_work_item_assignment(
                project_id=project_id,
                workspace_id=workspace_id,
                issue_type=validated_data.get("type"),
                parent=validated_data.get("parent"),
            )
        except WorkItemInvariantError as exc:
            raise serializers.ValidationError({exc.field: exc.message}) from exc

        resolved_property_values = (
            self._resolve_property_values(property_values, validated_data.get("type"))
            if property_values is not None
            else None
        )

        issue = Issue.objects.create(**validated_data, project_id=project_id)

        # Fork (see FORK.md row 341): of two requests with one key, the second fails here and rolls back.
        if self.context.get("create_key") is not None:
            IssueSequence.objects.filter(issue=issue).update(create_key=self.context["create_key"])

        # Issue Audit Users
        created_by_id = issue.created_by_id
        updated_by_id = issue.updated_by_id

        if assignees is not None and len(assignees):
            try:
                with transaction.atomic():
                    IssueAssignee.objects.bulk_create(
                        [
                            IssueAssignee(
                                assignee_id=assignee_id,
                                issue=issue,
                                project_id=project_id,
                                workspace_id=workspace_id,
                                created_by_id=created_by_id,
                                updated_by_id=updated_by_id,
                            )
                            for assignee_id in assignees
                        ],
                        batch_size=10,
                    )
            except IntegrityError:
                pass
        else:
            # Then assign it to default assignee, if it is a valid assignee
            if (
                default_assignee_id is not None
                and ProjectMember.objects.filter(
                    member_id=default_assignee_id,
                    project_id=project_id,
                    role__gte=15,
                    is_active=True,
                ).exists()
            ):
                try:
                    with transaction.atomic():
                        IssueAssignee.objects.create(
                            assignee_id=default_assignee_id,
                            issue=issue,
                            project_id=project_id,
                            workspace_id=workspace_id,
                            created_by_id=created_by_id,
                            updated_by_id=updated_by_id,
                        )
                except IntegrityError:
                    pass

        if labels is not None and len(labels):
            try:
                with transaction.atomic():
                    IssueLabel.objects.bulk_create(
                        [
                            IssueLabel(
                                label_id=label_id,
                                issue=issue,
                                project_id=project_id,
                                workspace_id=workspace_id,
                                created_by_id=created_by_id,
                                updated_by_id=updated_by_id,
                            )
                            for label_id in labels
                        ],
                        batch_size=10,
                    )
            except IntegrityError:
                pass

        if resolved_property_values is not None:
            replace_property_values(issue, resolved_property_values, actor=self.context.get("property_values_actor"))

        # Fork (see FORK.md): copied sub-work items take the place of the
        # checklist, also of a chosen one, which the copied Workshop's own ones came from.
        if copy_sub_items_from is not None:
            try:
                self.copied_sub_items = copy_sub_items(
                    source_id=copy_sub_items_from, parent=issue, actor=self.context["sub_items_actor"]
                )
            except WorkItemInvariantError as exc:
                raise serializers.ValidationError({"error": exc.message}) from exc
            if self.copied_sub_items["created"]:
                return issue

        # Fork (see FORK.md): a new Workshop starts with the chosen checklist, or the default one.
        self.applied_checklist = apply_default_checklist(issue, actor=issue.created_by, template=checklist_template)

        return issue

    def update(self, instance, validated_data):
        assignees = validated_data.pop("assignee_ids", None)
        labels = validated_data.pop("label_ids", None)
        checklist_template = validated_data.pop("checklist_template", DEFAULT_TEMPLATE)

        # Related models
        project_id = instance.project_id
        workspace_id = instance.workspace_id
        created_by_id = instance.created_by_id
        updated_by_id = instance.updated_by_id

        if assignees is not None:
            IssueAssignee.objects.filter(issue=instance).delete()
            try:
                IssueAssignee.objects.bulk_create(
                    [
                        IssueAssignee(
                            assignee_id=assignee_id,
                            issue=instance,
                            project_id=project_id,
                            workspace_id=workspace_id,
                            created_by_id=created_by_id,
                            updated_by_id=updated_by_id,
                        )
                        for assignee_id in assignees
                    ],
                    batch_size=10,
                    ignore_conflicts=True,
                )
            except IntegrityError:
                pass

        if labels is not None:
            IssueLabel.objects.filter(issue=instance).delete()
            try:
                IssueLabel.objects.bulk_create(
                    [
                        IssueLabel(
                            label_id=label_id,
                            issue=instance,
                            project_id=project_id,
                            workspace_id=workspace_id,
                            created_by_id=created_by_id,
                            updated_by_id=updated_by_id,
                        )
                        for label_id in labels
                    ],
                    batch_size=10,
                    ignore_conflicts=True,
                )
            except IntegrityError:
                pass

        # Fork (see FORK.md): a hand-set due date stops following the workshop,
        # and a work item that becomes a Workshop gets the chosen or default checklist.
        if "target_date" in validated_data and validated_data["target_date"] != instance.target_date:
            mark_due_dates_manual([instance.id])
        became_workshop = "type" in validated_data and validated_data["type"].pk != instance.type_id

        # Time updation occues even when other related models are updated
        instance.updated_at = timezone.now()
        instance = super().update(instance, validated_data)
        if became_workshop:
            apply_default_checklist(instance, actor=instance.updated_by, template=checklist_template)
        return instance


class IssueActivitySerializer(BaseSerializer):
    actor_detail = UserLiteSerializer(read_only=True, source="actor")
    issue_detail = IssueHistoryItemSerializer(read_only=True, source="issue")
    project_detail = ProjectLiteSerializer(read_only=True, source="project")
    workspace_detail = WorkspaceLiteSerializer(read_only=True, source="workspace")
    source_data = serializers.SerializerMethodField()

    def get_source_data(self, obj):
        if hasattr(obj, "issue") and hasattr(obj.issue, "source_data") and obj.issue.source_data:
            return {
                "source": obj.issue.source_data[0].source,
                "source_email": obj.issue.source_data[0].source_email,
                "extra": obj.issue.source_data[0].extra,
            }
        return None

    class Meta:
        model = IssueActivity
        fields = "__all__"


class ProjectUserPropertySerializer(BaseSerializer):
    class Meta:
        model = ProjectUserProperty
        fields = "__all__"
        read_only_fields = ["user", "workspace", "project"]


class LabelSerializer(BaseSerializer):
    class Meta:
        model = Label
        fields = [
            "parent",
            "name",
            "color",
            "id",
            "project_id",
            "workspace_id",
            "sort_order",
        ]
        read_only_fields = ["workspace", "project"]

    def validate_name(self, value):
        project_id = self.context.get("project_id")

        label = Label.objects.filter(project_id=project_id, name__iexact=value)

        if self.instance:
            label = label.exclude(id=self.instance.pk)

        if label.exists():
            raise serializers.ValidationError(detail="LABEL_NAME_ALREADY_EXISTS")

        return value


class LabelLiteSerializer(BaseSerializer):
    class Meta:
        model = Label
        fields = ["id", "name", "color"]


class IssueLabelSerializer(BaseSerializer):
    class Meta:
        model = IssueLabel
        fields = "__all__"
        read_only_fields = ["workspace", "project"]


class IssueRelationSerializer(BaseSerializer):
    id = serializers.UUIDField(source="related_issue.id", read_only=True)
    project_id = serializers.PrimaryKeyRelatedField(source="related_issue.project_id", read_only=True)
    sequence_id = serializers.IntegerField(source="related_issue.sequence_id", read_only=True)
    name = serializers.CharField(source="related_issue.name", read_only=True)
    relation_type = serializers.CharField(read_only=True)
    state_id = serializers.UUIDField(source="related_issue.state.id", read_only=True)
    priority = serializers.CharField(source="related_issue.priority", read_only=True)
    assignee_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=User.objects.all()),
        write_only=True,
        required=False,
    )

    class Meta:
        model = IssueRelation
        fields = [
            "id",
            "project_id",
            "sequence_id",
            "relation_type",
            "name",
            "state_id",
            "priority",
            "assignee_ids",
            "created_by",
            "created_at",
            "updated_at",
            "updated_by",
        ]
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "created_at",
            "updated_by",
            "updated_at",
        ]


class RelatedIssueSerializer(BaseSerializer):
    id = serializers.UUIDField(source="issue.id", read_only=True)
    project_id = serializers.PrimaryKeyRelatedField(source="issue.project_id", read_only=True)
    sequence_id = serializers.IntegerField(source="issue.sequence_id", read_only=True)
    name = serializers.CharField(source="issue.name", read_only=True)
    relation_type = serializers.CharField(read_only=True)
    state_id = serializers.UUIDField(source="issue.state.id", read_only=True)
    priority = serializers.CharField(source="issue.priority", read_only=True)
    assignee_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=User.objects.all()),
        write_only=True,
        required=False,
    )

    class Meta:
        model = IssueRelation
        fields = [
            "id",
            "project_id",
            "sequence_id",
            "relation_type",
            "name",
            "state_id",
            "priority",
            "assignee_ids",
            "created_by",
            "created_at",
            "updated_by",
            "updated_at",
        ]
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "created_at",
            "updated_by",
            "updated_at",
        ]


class IssueAssigneeSerializer(BaseSerializer):
    assignee_details = UserLiteSerializer(read_only=True, source="assignee")

    class Meta:
        model = IssueAssignee
        fields = "__all__"


class CycleBaseSerializer(BaseSerializer):
    class Meta:
        model = Cycle
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]


class IssueCycleDetailSerializer(BaseSerializer):
    cycle_detail = CycleBaseSerializer(read_only=True, source="cycle")

    class Meta:
        model = CycleIssue
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]


class ModuleBaseSerializer(BaseSerializer):
    class Meta:
        model = Module
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]


class IssueModuleDetailSerializer(BaseSerializer):
    module_detail = ModuleBaseSerializer(read_only=True, source="module")

    class Meta:
        model = ModuleIssue
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]


class IssueLinkSerializer(BaseSerializer):
    created_by_detail = UserLiteSerializer(read_only=True, source="created_by")

    class Meta:
        model = IssueLink
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "project",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "issue",
        ]

    def to_internal_value(self, data):
        # Modify the URL before validation by appending http:// if missing
        url = data.get("url", "")
        if url and not url.startswith(("http://", "https://")):
            data["url"] = "http://" + url

        return super().to_internal_value(data)

    def validate_url(self, value):
        # Use Django's built-in URLValidator for validation
        url_validator = URLValidator()
        try:
            url_validator(value)
        except ValidationError:
            raise serializers.ValidationError({"error": "Invalid URL format."})

        return value

    # Validation if url already exists
    def create(self, validated_data):
        if IssueLink.objects.filter(url=validated_data.get("url"), issue_id=validated_data.get("issue_id")).exists():
            raise serializers.ValidationError({"error": "URL already exists for this Issue"})
        return IssueLink.objects.create(**validated_data)

    def update(self, instance, validated_data):
        if (
            IssueLink.objects.filter(url=validated_data.get("url"), issue_id=instance.issue_id)
            .exclude(pk=instance.id)
            .exists()
        ):
            raise serializers.ValidationError({"error": "URL already exists for this Issue"})

        return super().update(instance, validated_data)


class IssueLinkLiteSerializer(BaseSerializer):
    class Meta:
        model = IssueLink
        fields = [
            "id",
            "issue_id",
            "title",
            "url",
            "metadata",
            "created_by_id",
            "created_at",
        ]
        read_only_fields = fields


class IssueAttachmentSerializer(BaseSerializer):
    asset_url = serializers.CharField(read_only=True)
    storage_metadata = PublicStorageMetadataField()

    class Meta:
        model = FileAsset
        fields = "__all__"
        read_only_fields = [field.name for field in FileAsset._meta.fields]


class IssueAttachmentLiteSerializer(DynamicBaseSerializer):
    class Meta:
        model = FileAsset
        fields = [
            "id",
            "asset",
            "attributes",
            # "issue_id",
            "created_by",
            "updated_at",
            "updated_by",
            "asset_url",
        ]
        read_only_fields = fields


class IssueReactionSerializer(BaseSerializer):
    actor_detail = UserLiteSerializer(read_only=True, source="actor")

    class Meta:
        model = IssueReaction
        fields = "__all__"
        read_only_fields = ["workspace", "project", "issue", "actor", "deleted_at"]

    def validate_reaction(self, value):
        if not is_valid_reaction(value):
            raise serializers.ValidationError(REACTION_ERROR)
        return value


class IssueReactionLiteSerializer(DynamicBaseSerializer):
    display_name = serializers.CharField(source="actor.display_name", read_only=True)

    class Meta:
        model = IssueReaction
        fields = ["id", "actor", "issue", "reaction", "display_name"]


class CommentReactionSerializer(BaseSerializer):
    display_name = serializers.CharField(source="actor.display_name", read_only=True)

    class Meta:
        model = CommentReaction
        fields = [
            "id",
            "actor",
            "comment",
            "reaction",
            "display_name",
            "deleted_at",
            "workspace",
            "project",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = ["workspace", "project", "comment", "actor", "deleted_at", "created_by", "updated_by"]

    def validate_reaction(self, value):
        if not is_valid_reaction(value):
            raise serializers.ValidationError(REACTION_ERROR)
        return value


class IssueVoteSerializer(BaseSerializer):
    actor_detail = UserLiteSerializer(read_only=True, source="actor")

    class Meta:
        model = IssueVote
        fields = ["issue", "vote", "workspace", "project", "actor", "actor_detail"]
        read_only_fields = fields


class IssueCommentSerializer(BaseSerializer):
    actor_detail = UserLiteSerializer(read_only=True, source="actor")
    issue_detail = IssueHistoryItemSerializer(read_only=True, source="issue")
    project_detail = ProjectLiteSerializer(read_only=True, source="project")
    workspace_detail = WorkspaceLiteSerializer(read_only=True, source="workspace")
    comment_reactions = CommentReactionSerializer(read_only=True, many=True)
    is_member = serializers.BooleanField(read_only=True)

    class Meta:
        model = IssueComment
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "project",
            "issue",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):
        if "comment_html" in attrs and attrs["comment_html"]:
            is_valid, error_msg, sanitized_html = validate_html_content(attrs["comment_html"])
            if not is_valid:
                raise serializers.ValidationError({"comment_html": "HTML content is not valid"})
            if sanitized_html is not None:
                attrs["comment_html"] = sanitized_html
        return attrs


class IssueStateFlatSerializer(BaseSerializer):
    state_detail = StateLiteSerializer(read_only=True, source="state")
    project_detail = ProjectLiteSerializer(read_only=True, source="project")

    class Meta:
        model = Issue
        fields = ["id", "sequence_id", "name", "state_detail", "project_detail"]


# Issue Serializer with state details
class IssueStateSerializer(DynamicBaseSerializer):
    label_details = LabelLiteSerializer(read_only=True, source="labels", many=True)
    state_detail = StateLiteSerializer(read_only=True, source="state")
    project_detail = ProjectLiteSerializer(read_only=True, source="project")
    assignee_details = UserLiteSerializer(read_only=True, source="assignees", many=True)
    sub_issues_count = serializers.IntegerField(read_only=True)
    attachment_count = serializers.IntegerField(read_only=True)
    link_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Issue
        fields = "__all__"


class IssueIntakeSerializer(DynamicBaseSerializer):
    label_ids = serializers.ListField(child=serializers.UUIDField(), required=False)

    class Meta:
        model = Issue
        fields = [
            "id",
            "name",
            "priority",
            "sequence_id",
            "project_id",
            "created_at",
            "label_ids",
            "created_by",
        ]
        read_only_fields = fields


class IssueSerializer(DynamicBaseSerializer):
    # ids
    cycle_id = serializers.PrimaryKeyRelatedField(read_only=True)
    module_ids = serializers.ListField(child=serializers.UUIDField(), required=False)

    # Many to many
    label_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    assignee_ids = serializers.ListField(child=serializers.UUIDField(), required=False)

    # Count items
    sub_issues_count = serializers.IntegerField(read_only=True)
    attachment_count = serializers.IntegerField(read_only=True)
    link_count = serializers.IntegerField(read_only=True)
    is_epic = serializers.SerializerMethodField()

    def get_is_epic(self, obj):
        return bool(obj.type_id and obj.type.is_epic)

    class Meta:
        model = Issue
        fields = [
            "id",
            "name",
            "state_id",
            "sort_order",
            "completed_at",
            "estimate_point",
            "priority",
            "start_date",
            "target_date",
            "sequence_id",
            "project_id",
            "parent_id",
            "type_id",
            "is_epic",
            "cycle_id",
            "module_ids",
            "label_ids",
            "assignee_ids",
            "sub_issues_count",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
            "attachment_count",
            "link_count",
            "is_draft",
            "archived_at",
        ]
        read_only_fields = fields

    def validate(self, data):
        if (
            data.get("state_id")
            and not State.objects.filter(project_id=self.context.get("project_id"), pk=data.get("state_id")).exists()
        ):
            raise serializers.ValidationError("State is not valid please pass a valid state_id")
        return data


class IssueListDetailSerializer(serializers.Serializer):
    def __init__(self, *args, **kwargs):
        # Extract expand parameter and store it as instance variable
        self.expand = kwargs.pop("expand", []) or []
        # Extract fields parameter and store it as instance variable
        self.fields = kwargs.pop("fields", []) or []
        super().__init__(*args, **kwargs)

    def get_module_ids(self, obj):
        return [module.module_id for module in obj.issue_module.all()]

    def get_label_ids(self, obj):
        return [label.label_id for label in obj.label_issue.all()]

    def get_assignee_ids(self, obj):
        return [assignee.assignee_id for assignee in obj.issue_assignee.all()]

    def to_representation(self, instance):
        data = {
            # Basic fields
            "id": instance.id,
            "name": instance.name,
            "state_id": instance.state_id,
            "sort_order": instance.sort_order,
            "completed_at": instance.completed_at,
            "estimate_point": instance.estimate_point_id,
            "priority": instance.priority,
            "start_date": instance.start_date,
            "target_date": instance.target_date,
            "sequence_id": instance.sequence_id,
            "project_id": instance.project_id,
            "parent_id": instance.parent_id,
            "type_id": instance.type_id,
            "is_epic": bool(instance.type_id and instance.type.is_epic),
            "created_at": instance.created_at,
            "updated_at": instance.updated_at,
            "created_by": instance.created_by_id,
            "updated_by": instance.updated_by_id,
            "is_draft": instance.is_draft,
            "archived_at": instance.archived_at,
            # Computed fields
            "cycle_id": instance.cycle_id,
            "module_ids": self.get_module_ids(instance),
            "label_ids": self.get_label_ids(instance),
            "assignee_ids": self.get_assignee_ids(instance),
            "sub_issues_count": instance.sub_issues_count,
            "attachment_count": instance.attachment_count,
            "link_count": instance.link_count,
        }

        # Handle expanded fields only when requested - using direct field access
        if self.expand:
            if "issue_relation" in self.expand:
                relations = []
                for relation in instance.issue_relation.all():
                    related_issue = relation.related_issue
                    # If the related issue is deleted, skip it
                    if not related_issue:
                        continue
                    # Add the related issue to the relations list
                    relations.append(
                        {
                            "id": related_issue.id,
                            "project_id": related_issue.project_id,
                            "sequence_id": related_issue.sequence_id,
                            "name": related_issue.name,
                            "relation_type": relation.relation_type,
                            "state_id": related_issue.state_id,
                            "priority": related_issue.priority,
                            "created_by": related_issue.created_by_id,
                            "created_at": related_issue.created_at,
                            "updated_at": related_issue.updated_at,
                            "updated_by": related_issue.updated_by_id,
                        }
                    )
                data["issue_relation"] = relations

            if "issue_related" in self.expand:
                related = []
                for relation in instance.issue_related.all():
                    issue = relation.issue
                    # If the related issue is deleted, skip it
                    if not issue:
                        continue
                    # Add the related issue to the related list
                    related.append(
                        {
                            "id": issue.id,
                            "project_id": issue.project_id,
                            "sequence_id": issue.sequence_id,
                            "name": issue.name,
                            "relation_type": relation.relation_type,
                            "state_id": issue.state_id,
                            "priority": issue.priority,
                            "created_by": issue.created_by_id,
                            "created_at": issue.created_at,
                            "updated_at": issue.updated_at,
                            "updated_by": issue.updated_by_id,
                        }
                    )
                data["issue_related"] = related

        return data


class IssueLiteSerializer(DynamicBaseSerializer):
    is_epic = serializers.SerializerMethodField()

    def get_is_epic(self, obj):
        return bool(obj.type_id and obj.type.is_epic)

    class Meta:
        model = Issue
        fields = ["id", "sequence_id", "project_id", "type_id", "is_epic"]
        read_only_fields = fields


class IssueDetailSerializer(IssueSerializer):
    description_html = serializers.CharField()
    is_subscribed = serializers.BooleanField(read_only=True)
    is_intake = serializers.BooleanField(read_only=True)

    class Meta(IssueSerializer.Meta):
        fields = IssueSerializer.Meta.fields + [
            "description_html",
            "is_subscribed",
            "is_intake",
        ]
        read_only_fields = fields


class IssuePublicSerializer(BaseSerializer):
    project_detail = ProjectLiteSerializer(read_only=True, source="project")
    state_detail = StateLiteSerializer(read_only=True, source="state")
    reactions = IssueReactionSerializer(read_only=True, many=True, source="issue_reactions")
    votes = IssueVoteSerializer(read_only=True, many=True)

    class Meta:
        model = Issue
        fields = [
            "id",
            "name",
            "description_html",
            "sequence_id",
            "state",
            "state_detail",
            "project",
            "project_detail",
            "workspace",
            "priority",
            "target_date",
            "reactions",
            "votes",
        ]
        read_only_fields = fields


class IssueSubscriberSerializer(BaseSerializer):
    class Meta:
        model = IssueSubscriber
        fields = "__all__"
        read_only_fields = ["workspace", "project", "issue"]


class IssueVersionDetailSerializer(BaseSerializer):
    class Meta:
        model = IssueVersion
        fields = [
            "id",
            "workspace",
            "project",
            "issue",
            "parent",
            "state",
            "estimate_point",
            "name",
            "priority",
            "start_date",
            "target_date",
            "assignees",
            "sequence_id",
            "labels",
            "sort_order",
            "completed_at",
            "archived_at",
            "is_draft",
            "external_source",
            "external_id",
            "type",
            "cycle",
            "modules",
            "meta",
            "name",
            "last_saved_at",
            "owned_by",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = ["workspace", "project", "issue"]


class IssueDescriptionVersionDetailSerializer(BaseSerializer):
    class Meta:
        model = IssueDescriptionVersion
        fields = [
            "id",
            "workspace",
            "project",
            "issue",
            "description_binary",
            "description_html",
            "description_stripped",
            "description_json",
            "last_saved_at",
            "owned_by",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = ["workspace", "project", "issue"]
