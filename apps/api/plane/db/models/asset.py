# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from uuid import uuid4

# Django import
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

# Module import
from plane.utils.path_validator import sanitize_filename

from .base import BaseModel
from .project import ProjectMember


def get_upload_path(instance, filename):
    filename = sanitize_filename(filename) or uuid4().hex
    if instance.workspace_id is not None:
        return f"{instance.workspace.id}/{uuid4().hex}-{filename}"
    if instance.entity_type in (
        FileAsset.EntityTypeContext.INSTANCE_LOGO,
        FileAsset.EntityTypeContext.INSTANCE_LOGIN_BACKGROUND,
        FileAsset.EntityTypeContext.INSTANCE_FAVICON,
    ):
        # Owned by the instance, not by the administrator who happened to
        # upload it, so it does not sit under a personal prefix.
        return f"instance/{uuid4().hex}-{filename}"
    return f"user-{uuid4().hex}-{filename}"


def file_size(value):
    if value.size > settings.FILE_SIZE_LIMIT:
        raise ValidationError("File too large. Size should not exceed 5 MB.")


class FileAsset(BaseModel):
    """
    A file asset.
    """

    class EntityTypeContext(models.TextChoices):
        ISSUE_ATTACHMENT = "ISSUE_ATTACHMENT"
        ISSUE_DESCRIPTION = "ISSUE_DESCRIPTION"
        COMMENT_DESCRIPTION = "COMMENT_DESCRIPTION"
        PAGE_DESCRIPTION = "PAGE_DESCRIPTION"
        USER_COVER = "USER_COVER"
        USER_AVATAR = "USER_AVATAR"
        WORKSPACE_LOGO = "WORKSPACE_LOGO"
        PROJECT_COVER = "PROJECT_COVER"
        DRAFT_ISSUE_ATTACHMENT = "DRAFT_ISSUE_ATTACHMENT"
        DRAFT_ISSUE_DESCRIPTION = "DRAFT_ISSUE_DESCRIPTION"
        # Fork (see FORK.md): the sign-in page belongs to the instance rather
        # than to any workspace, and is shown before anyone has signed in.
        INSTANCE_LOGO = "INSTANCE_LOGO"
        INSTANCE_LOGIN_BACKGROUND = "INSTANCE_LOGIN_BACKGROUND"
        INSTANCE_FAVICON = "INSTANCE_FAVICON"

    attributes = models.JSONField(default=dict)
    asset = models.FileField(upload_to=get_upload_path, max_length=800)
    user = models.ForeignKey("db.User", on_delete=models.CASCADE, null=True, related_name="assets")
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, null=True, related_name="assets")
    draft_issue = models.ForeignKey("db.DraftIssue", on_delete=models.CASCADE, null=True, related_name="assets")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, null=True, related_name="assets")
    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, null=True, related_name="assets")
    comment = models.ForeignKey("db.IssueComment", on_delete=models.CASCADE, null=True, related_name="assets")
    page = models.ForeignKey("db.Page", on_delete=models.CASCADE, null=True, related_name="assets")
    entity_type = models.CharField(max_length=255, null=True, blank=True)
    entity_identifier = models.CharField(max_length=255, null=True, blank=True)
    is_deleted = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False)
    external_id = models.CharField(max_length=255, null=True, blank=True)
    external_source = models.CharField(max_length=255, null=True, blank=True)
    size = models.FloatField(default=0)
    is_uploaded = models.BooleanField(default=False)
    upload_validation_version = models.SmallIntegerField(
        default=0,
        editable=False,
    )
    storage_metadata = models.JSONField(default=dict, null=True, blank=True)

    class Meta:
        verbose_name = "File Asset"
        verbose_name_plural = "File Assets"
        db_table = "file_assets"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["entity_type"], name="asset_entity_type_idx"),
            models.Index(fields=["entity_identifier"], name="asset_entity_identifier_idx"),
            models.Index(fields=["entity_type", "entity_identifier"], name="asset_entity_idx"),
            models.Index(fields=["asset"], name="asset_asset_idx"),
        ]

    def __str__(self):
        return str(self.asset)

    @property
    def asset_url(self):
        if (
            self.entity_type == self.EntityTypeContext.WORKSPACE_LOGO
            or self.entity_type == self.EntityTypeContext.USER_AVATAR
            or self.entity_type == self.EntityTypeContext.USER_COVER
            or self.entity_type == self.EntityTypeContext.PROJECT_COVER
        ):
            return f"/api/assets/v2/static/{self.id}/"

        if self.entity_type == self.EntityTypeContext.ISSUE_ATTACHMENT:
            return f"/api/assets/v2/workspaces/{self.workspace.slug}/projects/{self.project_id}/issues/{self.issue_id}/attachments/{self.id}/"  # noqa: E501

        if self.entity_type in [
            self.EntityTypeContext.ISSUE_DESCRIPTION,
            self.EntityTypeContext.COMMENT_DESCRIPTION,
            self.EntityTypeContext.PAGE_DESCRIPTION,
            self.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION,
        ]:
            return f"/api/assets/v2/workspaces/{self.workspace.slug}/projects/{self.project_id}/{self.id}/"

        return None

    def owning_project_id(self):
        """The project that owns this asset.

        ``project_id``, or for an older row stored without one, the project of the
        work item or comment it is bound to (soft-deleted ones included). None when
        it is bound to neither, or when the bound row is not in the asset's
        workspace.
        """
        if self.project_id:
            return self.project_id

        from .issue import Issue, IssueComment

        if self.issue_id:
            return (
                Issue.all_objects.filter(pk=self.issue_id, workspace_id=self.workspace_id)
                .values_list("project_id", flat=True)
                .first()
            )
        if self.comment_id:
            return (
                IssueComment.all_objects.filter(pk=self.comment_id, workspace_id=self.workspace_id)
                .values_list("project_id", flat=True)
                .first()
            )
        return None

    def is_project_accessible_to(self, user):
        """Return whether ``user`` may read this asset within its project.

        The user must be an active member of the asset's project. A restricted guest
        (a GUEST of a project with ``guest_view_all_features`` off) also only reaches
        the assets of issues they created, together with those issues' comments: the
        rule ``issue_hidden_from_guest`` applies to the issue sub-resource endpoints.

        Callers still check workspace access (the endpoint's permission class or
        ``allow_permission(..., level="WORKSPACE")``). Lives on the model so the app and
        external-API asset views share one rule.

        The project is ``owning_project_id()``: an older asset stored without a
        project but bound to a work item or comment is checked against that work
        item's project. Assets bound to no project at all (workspace logos, user
        avatars and covers) are workspace-level, so this returns True for them; one
        whose bound work item or comment cannot be resolved returns False.
        """
        project_id = self.owning_project_id()
        if project_id is None:
            return not (self.issue_id or self.comment_id)
        # Scope the membership to the asset's workspace as well as its project.
        membership = (
            ProjectMember.objects.filter(
                member=user,
                workspace_id=self.workspace_id,
                project_id=project_id,
                is_active=True,
            )
            .values("role", "project__guest_view_all_features")
            .first()
        )
        if membership is None:
            return False
        from plane.utils.guest_visibility import is_restricted_membership

        if not is_restricted_membership(membership["role"], membership["project__guest_view_all_features"]):
            return True

        issue_id = self.issue_id or (self.comment.issue_id if self.comment_id else None)
        if issue_id is None:
            return True

        from .issue import Issue

        # Issue.objects, as issue detail uses, so the guest's own archived and draft issues stay visible.
        return Issue.objects.filter(pk=issue_id, project_id=project_id, created_by=user).exists()
