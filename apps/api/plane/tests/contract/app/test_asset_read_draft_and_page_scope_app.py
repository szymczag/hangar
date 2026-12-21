# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Pins two asset read rules of ``can_read_file_asset`` and the by-id asset route.

- A draft work item is visible only to its creator, so only the user who uploaded
  a draft's image reads it. Another project member, a project admin and a
  workspace admin do not (GHSA-rjjj-39cp-p75r).
- Only its owner reads an image of a private page: a restricted guest, a member
  and an admin of the project do not, whether the image carries a project or
  not. The restricted-guest rule for public pages (GHSA-hv5g-8mxm-8262) is
  pinned in ``test_guest_page_asset_read_app.py``.

Every refusal on the by-id route is checked against the owner's request to the
same URL, which is redirected to a presigned URL.
"""

from unittest import mock
from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    DraftIssue,
    FileAsset,
    Page,
    Project,
    ProjectMember,
    ProjectPage,
    User,
    WorkspaceMember,
)
from plane.utils.file_asset_permissions import can_read_file_asset
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION

ADMIN, MEMBER, GUEST = 20, 15, 5


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Scope", identifier="SCP", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=ADMIN)
    return project


def _user(workspace, project, *, workspace_role, project_role):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=workspace_role)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=project_role)
    return user


def _asset(workspace, *, created_by, entity_type, **fields):
    asset = FileAsset(
        attributes={"name": "image.png", "type": "image/png", "size": 24},
        asset=f"{workspace.id}/{uuid4().hex}-image.png",
        size=24,
        workspace=workspace,
        created_by=created_by,
        entity_type=entity_type,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
        **fields,
    )
    asset.save(disable_auto_set_user=True)
    return asset


def _draft_asset(workspace, project, owner):
    draft = DraftIssue(name="Private draft", workspace=workspace, project=project, created_by=owner)
    draft.save(disable_auto_set_user=True)
    return _asset(
        workspace,
        created_by=owner,
        entity_type=FileAsset.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION,
        project=project,
        draft_issue=draft,
    )


def _page_asset(workspace, project, owner, *, access, with_project):
    page = Page.objects.create(name="Page", workspace=workspace, owned_by=owner, access=access)
    ProjectPage.objects.create(project=project, page=page, workspace=workspace)
    return _asset(
        workspace,
        created_by=owner,
        entity_type=FileAsset.EntityTypeContext.PAGE_DESCRIPTION,
        project=project if with_project else None,
        page=page,
    )


def _get_by_id(user, workspace, project, asset):
    client = APIClient()
    client.force_authenticate(user=user)
    with mock.patch("plane.app.views.asset.v2.S3Storage") as storage_class:
        storage_class.return_value.generate_presigned_url.return_value = "https://storage.invalid/object"
        response = client.get(f"/api/assets/v2/workspaces/{workspace.slug}/projects/{project.id}/{asset.id}/")
    return response, storage_class.return_value.generate_presigned_url


def _assert_refused_where_owner_reads(*, owner, other, workspace, project, asset):
    response, presign = _get_by_id(owner, workspace, project, asset)
    assert response.status_code == status.HTTP_302_FOUND
    presign.assert_called_once()

    response, presign = _get_by_id(other, workspace, project, asset)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    presign.assert_not_called()


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftAssetRead:
    def test_only_the_draft_creator_reads_its_image(self, workspace, project):
        owner = _user(workspace, project, workspace_role=MEMBER, project_role=MEMBER)
        asset = _draft_asset(workspace, project, owner)

        assert can_read_file_asset(user_id=owner.id, asset=asset) is True

    @pytest.mark.parametrize(
        "workspace_role, project_role",
        [(MEMBER, MEMBER), (MEMBER, ADMIN), (ADMIN, ADMIN)],
        ids=["project-member", "project-admin", "workspace-admin"],
    )
    def test_nobody_else_reads_another_users_draft_image(self, workspace, project, workspace_role, project_role):
        owner = _user(workspace, project, workspace_role=MEMBER, project_role=MEMBER)
        other = _user(workspace, project, workspace_role=workspace_role, project_role=project_role)
        asset = _draft_asset(workspace, project, owner)

        assert can_read_file_asset(user_id=other.id, asset=asset) is False
        _assert_refused_where_owner_reads(owner=owner, other=other, workspace=workspace, project=project, asset=asset)


@pytest.mark.contract
@pytest.mark.django_db
class TestPrivatePageAssetRead:
    @pytest.mark.parametrize("with_project", [True, False], ids=["with-project", "without-project"])
    def test_only_the_owner_reads_a_private_page_image(self, workspace, project, with_project):
        owner = _user(workspace, project, workspace_role=MEMBER, project_role=MEMBER)
        asset = _page_asset(workspace, project, owner, access=Page.PRIVATE_ACCESS, with_project=with_project)

        assert can_read_file_asset(user_id=owner.id, asset=asset) is True
        for workspace_role, project_role in [(GUEST, GUEST), (MEMBER, MEMBER), (ADMIN, ADMIN)]:
            other = _user(workspace, project, workspace_role=workspace_role, project_role=project_role)
            assert can_read_file_asset(user_id=other.id, asset=asset) is False

    def test_the_by_id_route_refuses_a_restricted_guest_where_the_owner_reads(self, workspace, project):
        owner = _user(workspace, project, workspace_role=MEMBER, project_role=MEMBER)
        guest = _user(workspace, project, workspace_role=GUEST, project_role=GUEST)
        # The project route serves only assets that carry this project.
        asset = _page_asset(workspace, project, owner, access=Page.PRIVATE_ACCESS, with_project=True)

        _assert_refused_where_owner_reads(owner=owner, other=guest, workspace=workspace, project=project, asset=asset)
