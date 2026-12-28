# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The images of a copied work item and its sub-work items, against a real object store.

Each copy ends with its own files, so deleting the original afterwards, which
deletes its files' rows too, leaves the copies' images readable.
"""

import uuid
from unittest import mock

import pytest
from rest_framework.test import APIClient

from plane.bgtasks.copy_s3_object import copy_s3_objects_of_description_and_assets
from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.db.models import FileAsset, Issue, Project, ProjectMember, State
from plane.ext.services.issue_types import ensure_project_system_types
from plane.tests.integration.test_project_copy_assets import PNG
from plane.utils.file_asset_permissions import can_read_file_asset
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION


@pytest.mark.storage
@pytest.mark.django_db
def test_the_copies_keep_their_images_when_the_original_is_deleted(
    object_store, workspace, create_user, django_capture_on_commit_callbacks
):
    client, bucket, prefix = object_store
    project = Project.objects.create(name="Images", identifier="IMG", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    State.objects.create(name="Todo", group="unstarted", project=project, workspace=workspace, default=True)
    ensure_project_system_types(project)

    def with_image(name, parent=None):
        issue = Issue.objects.create(name=name, project=project, workspace=workspace, parent=parent)
        key = f"{prefix}{uuid.uuid4().hex}.png"
        client.put_object(Bucket=bucket, Key=key, Body=PNG, ContentType="image/png")
        asset = FileAsset.objects.create(
            attributes={"name": "diagram.png", "type": "image/png", "size": len(PNG)},
            asset=key,
            size=len(PNG),
            entity_type=FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
            issue=issue,
            project=project,
            workspace=workspace,
            is_uploaded=True,
            upload_validation_version=UPLOAD_VALIDATION_VERSION,
        )
        html = f'<p>{name}</p><image-component src="{asset.id}"></image-component>'
        Issue.objects.filter(pk=issue.pk).update(description_html=html)
        return issue, html

    source, html = with_image("Model")
    with_image("Step", parent=source)

    web = APIClient()
    web.force_authenticate(user=create_user)
    with (
        mock.patch("plane.bgtasks.issue_activities_task.issue_activity.delay"),
        mock.patch("plane.bgtasks.webhook_task.model_activity.delay"),
        mock.patch("plane.bgtasks.issue_description_version_task.issue_description_version_task.delay"),
        mock.patch.object(
            copy_s3_objects_of_description_and_assets,
            "delay",
            side_effect=lambda **task: copy_s3_objects_of_description_and_assets.apply(kwargs=task),
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        response = web.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/",
            {"name": "Copy", "description_html": html, "copy_sub_items_from": str(source.id)},
            format="json",
        )
    assert response.status_code == 201, response.data

    soft_delete_related_objects("db", "issue", source.pk)

    copy = Issue.objects.get(pk=response.data["id"])
    for issue in (copy, Issue.objects.get(parent=copy)):
        asset = FileAsset.objects.get(issue=issue)
        assert str(asset.id) in issue.description_html
        assert can_read_file_asset(user_id=create_user.id, asset=asset)
        assert client.get_object(Bucket=bucket, Key=asset.asset.name)["Body"].read() == PNG
    copies = [copy, *copy.parent_issue.all()]
    assert not FileAsset.objects.filter(issue__isnull=False).exclude(issue__in=copies).exists()
