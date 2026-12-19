# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""An image embedded in a page follows the page rule for a restricted guest.

A restricted guest (a GUEST of a project with ``guest_view_all_features`` off)
sees only the pages they own, so they read no image of another user's public
page by its id, through the asset itself or ``can_read_file_asset``. A page
image without a project counts only through a linked project where the caller
is not a restricted guest. Members, unrestricted guests and the page owner keep
reading it.
"""

from unittest import mock
from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import FileAsset, Page, Project, ProjectMember, ProjectPage, User, WorkspaceMember
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION
from plane.utils.file_asset_permissions import can_read_file_asset


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Pages", identifier="PGA", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return project


def _member(workspace, project, role):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role)
    return user


def _page_asset(workspace, project, owner, with_project=True):
    page = Page.objects.create(name="Public page", workspace=workspace, owned_by=owner, access=Page.PUBLIC_ACCESS)
    ProjectPage.objects.create(project=project, page=page, workspace=workspace)
    asset = FileAsset(
        attributes={"name": "image.png", "type": "image/png", "size": 24},
        asset=f"{workspace.id}/{uuid4().hex}-image.png",
        size=24,
        workspace=workspace,
        project=project if with_project else None,
        page=page,
        created_by=owner,
        entity_type=FileAsset.EntityTypeContext.PAGE_DESCRIPTION,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
    )
    asset.save(disable_auto_set_user=True)
    return asset


@pytest.mark.contract
@pytest.mark.django_db
class TestGuestPageAssetRead:
    @pytest.mark.parametrize("with_project", [True, False])
    def test_restricted_guest_reads_no_image_of_another_users_page(self, workspace, project, create_user, with_project):
        guest = _member(workspace, project, role=5)
        asset = _page_asset(workspace, project, create_user, with_project=with_project)

        assert can_read_file_asset(user_id=guest.id, asset=asset) is False

    def test_restricted_guest_gets_404_from_the_asset_endpoint(self, workspace, project, create_user):
        guest = _member(workspace, project, role=5)
        asset = _page_asset(workspace, project, create_user)
        client = APIClient()
        client.force_authenticate(user=guest)

        with mock.patch("plane.app.views.asset.v2.S3Storage") as storage_class:
            response = client.get(f"/api/assets/v2/workspaces/{workspace.slug}/projects/{project.id}/{asset.id}/")

        assert response.status_code == status.HTTP_404_NOT_FOUND
        storage_class.return_value.generate_presigned_url.assert_not_called()

    def test_restricted_guest_reads_the_image_of_their_own_page(self, workspace, project):
        guest = _member(workspace, project, role=5)
        asset = _page_asset(workspace, project, guest)

        assert can_read_file_asset(user_id=guest.id, asset=asset) is True

    @pytest.mark.parametrize("with_project", [True, False])
    def test_member_and_unrestricted_guest_read_it(self, workspace, project, create_user, with_project):
        member = _member(workspace, project, role=15)
        guest = _member(workspace, project, role=5)
        asset = _page_asset(workspace, project, create_user, with_project=with_project)

        assert can_read_file_asset(user_id=member.id, asset=asset) is True

        Project.objects.filter(pk=project.pk).update(guest_view_all_features=True)
        assert can_read_file_asset(user_id=guest.id, asset=asset) is True

    def test_image_without_project_counts_through_another_linked_project(self, workspace, project, create_user):
        guest = _member(workspace, project, role=5)
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(project=other, member=guest, workspace=workspace, role=15)
        asset = _page_asset(workspace, project, create_user, with_project=False)
        ProjectPage.objects.create(project=other, page=asset.page, workspace=workspace)

        assert can_read_file_asset(user_id=guest.id, asset=asset) is True
