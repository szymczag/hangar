# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import serializers

# Python imports
import re

# Module imports
from .base import BaseSerializer, DynamicBaseSerializer
from django.db.models import Max
from plane.app.serializers.workspace import WorkspaceLiteSerializer
from plane.app.serializers.user import UserLiteSerializer, UserAdminLiteSerializer
from plane.ext.utils.plain_text import PlainTextError, validate_single_line_text
from plane.db.models import (
    Project,
    ProjectMember,
    ProjectMemberInvite,
    ProjectIdentifier,
    DeployBoard,
    ProjectPublicMember,
    IssueSequence,
    FileAsset,
    WorkspaceMember,
)
from plane.authentication.services.invitations import project_invitation_expires_at
from plane.utils.content_validator import (
    validate_html_content,
)
from plane.ext.services import ensure_project_system_types


class ProjectSerializer(BaseSerializer):
    workspace_detail = WorkspaceLiteSerializer(source="workspace", read_only=True)
    inbox_view = serializers.BooleanField(read_only=True, source="intake_view")

    class Meta:
        model = Project
        fields = "__all__"
        # created_by/updated_by are audit fields set server-side by BaseModel.save()
        # from the request user; with fields="__all__" they are otherwise client-writable,
        # letting a caller forge project ownership/attribution. save() only backfills
        # created_by when it is None, so a supplied value would survive — mark them
        # read-only so the client value is ignored.
        read_only_fields = ["workspace", "deleted_at", "created_by", "updated_by"]

    def validate_cover_image_asset(self, value):
        """Only this project's own cover asset may be named here, or none.

        The field is a writable FK over every FileAsset. A caller who can edit one
        project (its creator, say) could otherwise point it at any asset -- another
        project's cover, an attachment, another workspace's file -- and the next
        cover upload would soft-delete that asset as the "previous" cover. Covers
        are bound through the asset endpoints, which check the role; the web app
        only ever sends null here.
        """
        if value is None:
            return value
        if (
            self.instance is None
            or value.entity_type != FileAsset.EntityTypeContext.PROJECT_COVER
            or value.project_id != self.instance.id
            or value.workspace_id != self.instance.workspace_id
        ):
            raise serializers.ValidationError("Choose a cover uploaded for this project.")
        return value

    def validate_estimate(self, value):
        # Only this project's own estimate (or null) can be linked
        if value is not None and (self.instance is None or value.project_id != self.instance.id):
            raise serializers.ValidationError("Invalid estimate.")
        return value

    def validate_name(self, name):
        project_id = self.instance.id if self.instance else None
        workspace_id = self.context["workspace_id"]

        # Fork (see FORK.md): upstream applies FORBIDDEN_IDENTIFIER_CHARS_PATTERN
        # here as well as to the identifier. That pattern forbids `- . ' & ( )`
        # among others, which is correct for an identifier -- it becomes part of
        # a work-item key and a URL -- and wrong for a display name, where those
        # characters are ordinary. It rejected "Pentest - Client X" and "v1.0",
        # so a great many real projects simply could not be created.
        #
        # The name is held instead to what a single line of human text has to
        # be: no control characters, no bidirectional overrides, and a length
        # cap. The identifier keeps the strict pattern, below.
        try:
            name = validate_single_line_text(name, max_length=255, field="Project name")
        except PlainTextError:
            raise serializers.ValidationError(detail="PROJECT_NAME_CANNOT_CONTAIN_SPECIAL_CHARACTERS")

        project = Project.objects.filter(name=name, workspace_id=workspace_id)

        if project_id:
            project = project.exclude(id=project_id)

        if project.exists():
            raise serializers.ValidationError(
                detail="PROJECT_NAME_ALREADY_EXIST",
            )

        return name

    def validate_identifier(self, identifier):
        project_id = self.instance.id if self.instance else None
        workspace_id = self.context["workspace_id"]

        if re.match(Project.FORBIDDEN_IDENTIFIER_CHARS_PATTERN, identifier):
            raise serializers.ValidationError(detail="PROJECT_IDENTIFIER_CANNOT_CONTAIN_SPECIAL_CHARACTERS")

        project = Project.objects.filter(identifier=identifier, workspace_id=workspace_id)

        if project_id:
            project = project.exclude(id=project_id)

        if project.exists():
            raise serializers.ValidationError(
                detail="PROJECT_IDENTIFIER_ALREADY_EXIST",
            )

        return identifier

    def validate(self, data):
        # project_lead / default_assignee must be active members of the workspace
        for field in ("project_lead", "default_assignee"):
            user = data.get(field)
            # an unchanged assignment may be resent after the user left the workspace
            if user is not None and self.instance and getattr(self.instance, f"{field}_id") == user.pk:
                continue
            if user is not None and not WorkspaceMember.objects.filter(
                workspace_id=self.context["workspace_id"], member=user, is_active=True
            ).exists():
                raise serializers.ValidationError({field: "The provided user is not a member of this workspace."})

        # Validate description content for security
        if "description_html" in data and data["description_html"]:
            is_valid, error_msg, sanitized_html = validate_html_content(str(data["description_html"]))
            # Update the data with sanitized HTML if available
            if sanitized_html is not None:
                data["description_html"] = sanitized_html

            if not is_valid:
                raise serializers.ValidationError({"error": "html content is not valid"})

        return data

    def create(self, validated_data):
        workspace_id = self.context["workspace_id"]

        project = Project.objects.create(**validated_data, workspace_id=workspace_id)
        ensure_project_system_types(project)

        ProjectIdentifier.objects.create(name=project.identifier, project=project, workspace_id=workspace_id)

        return project


class ProjectLiteSerializer(BaseSerializer):
    class Meta:
        model = Project
        fields = [
            "id",
            "identifier",
            "name",
            "cover_image",
            "cover_image_url",
            "logo_props",
            "description",
        ]
        read_only_fields = fields


class ProjectListSerializer(DynamicBaseSerializer):
    is_favorite = serializers.BooleanField(read_only=True)
    sort_order = serializers.FloatField(read_only=True)
    member_role = serializers.IntegerField(read_only=True)
    anchor = serializers.CharField(read_only=True)
    members = serializers.SerializerMethodField()
    cover_image_url = serializers.CharField(read_only=True)
    inbox_view = serializers.BooleanField(read_only=True, source="intake_view")
    next_work_item_sequence = serializers.SerializerMethodField()

    def get_members(self, obj):
        project_members = getattr(obj, "members_list", None)
        if project_members is not None:
            # Filter members by the project ID
            return [member.member_id for member in project_members if member.is_active and not member.member.is_bot]
        return []

    def get_next_work_item_sequence(self, obj):
        """Get the next sequence ID that will be assigned to a new issue"""
        max_sequence = IssueSequence.objects.filter(project_id=obj.id).aggregate(max_seq=Max("sequence"))["max_seq"]
        return (max_sequence + 1) if max_sequence else 1

    class Meta:
        model = Project
        fields = "__all__"


class ProjectDetailSerializer(BaseSerializer):
    # workspace = WorkSpaceSerializer(read_only=True)
    default_assignee = UserLiteSerializer(read_only=True)
    project_lead = UserLiteSerializer(read_only=True)
    is_favorite = serializers.BooleanField(read_only=True)
    sort_order = serializers.FloatField(read_only=True)
    member_role = serializers.IntegerField(read_only=True)
    anchor = serializers.CharField(read_only=True)

    class Meta:
        model = Project
        fields = "__all__"


class ProjectMemberSerializer(BaseSerializer):
    workspace = WorkspaceLiteSerializer(read_only=True)
    project = ProjectLiteSerializer(read_only=True)
    member = UserLiteSerializer(read_only=True)

    class Meta:
        model = ProjectMember
        fields = "__all__"
        read_only_fields = ["deleted_at", "created_by", "updated_by"]


class ProjectMemberPreferenceSerializer(BaseSerializer):
    class Meta:
        model = ProjectMember
        fields = ["preferences", "project_id", "member_id", "workspace_id"]

    def validate_preferences(self, value):
        preferences = self.instance.preferences

        preferences.update(value)
        return preferences


class ProjectMemberAdminSerializer(BaseSerializer):
    workspace = WorkspaceLiteSerializer(read_only=True)
    project = ProjectLiteSerializer(read_only=True)
    member = UserAdminLiteSerializer(read_only=True)

    class Meta:
        model = ProjectMember
        fields = "__all__"


class ProjectMemberRoleSerializer(DynamicBaseSerializer):
    original_role = serializers.IntegerField(source="role", read_only=True)

    class Meta:
        model = ProjectMember
        fields = ("id", "role", "member", "project", "original_role", "created_at")
        read_only_fields = ["original_role", "created_at"]


class ProjectMemberInviteSerializer(BaseSerializer):
    """What a project admin sees. Only the email carries the token, and ``message`` is the text of that email."""

    project = ProjectLiteSerializer(read_only=True)
    workspace = WorkspaceLiteSerializer(read_only=True)
    expires_at = serializers.SerializerMethodField()

    class Meta:
        model = ProjectMemberInvite
        exclude = ["token", "message"]

    def get_expires_at(self, obj):
        return serializers.DateTimeField().to_representation(project_invitation_expires_at(obj))


class ProjectMemberInvitePublicSerializer(BaseSerializer):
    """Safe read-only serializer for the public project invite GET endpoint.

    Intentionally excludes ``email`` and ``token`` so that an unauthenticated
    caller cannot retrieve the invitee's email address or the acceptance token
    (GHSA-2r58-hgv7-635q). ``message`` stays out because it is the text of the
    invitation email, link included, and of the project only the name is shown.
    ``is_invitee`` tells somebody signed in whether the invitation is theirs,
    without naming the address; it is null without a session.
    """

    project = serializers.SerializerMethodField()
    workspace = WorkspaceLiteSerializer(read_only=True)
    expires_at = serializers.SerializerMethodField()
    is_invitee = serializers.SerializerMethodField()

    class Meta:
        model = ProjectMemberInvite
        fields = [
            "id",
            "project",
            "workspace",
            "role",
            "accepted",
            "responded_at",
            "expires_at",
            "is_invitee",
        ]
        read_only_fields = fields

    def get_project(self, obj):
        return {"id": str(obj.project_id), "name": obj.project.name}

    def get_expires_at(self, obj):
        return serializers.DateTimeField().to_representation(project_invitation_expires_at(obj))

    def get_is_invitee(self, obj):
        user = self.context["request"].user
        return user.email.lower() == obj.email.lower() if user.is_authenticated else None


class ProjectIdentifierSerializer(BaseSerializer):
    class Meta:
        model = ProjectIdentifier
        fields = "__all__"


class ProjectMemberLiteSerializer(BaseSerializer):
    member = UserLiteSerializer(read_only=True)
    is_subscribed = serializers.BooleanField(read_only=True)

    class Meta:
        model = ProjectMember
        fields = ["member", "id", "is_subscribed"]
        read_only_fields = fields


class DeployBoardSerializer(BaseSerializer):
    project_details = ProjectLiteSerializer(read_only=True, source="project")
    workspace_detail = WorkspaceLiteSerializer(read_only=True, source="workspace")

    class Meta:
        model = DeployBoard
        fields = "__all__"
        # The published entity is fixed when the board is created from the URL project.
        read_only_fields = ["workspace", "project", "anchor", "entity_identifier", "entity_name"]

    def validate_intake(self, intake):
        # A board can only publish an intake from its own project.
        if intake and intake.project_id != getattr(self.instance, "project_id", None):
            raise serializers.ValidationError("Intake is not valid please pass a valid intake")
        return intake


class ProjectPublicMemberSerializer(BaseSerializer):
    class Meta:
        model = ProjectPublicMember
        fields = "__all__"
        read_only_fields = ["workspace", "project", "member"]
