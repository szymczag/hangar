# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for who may lock, unlock, archive and restore a page.

- A page's lock state and archive date change only through the lock and
  archive endpoints. Page create and update ignore ``is_locked``,
  ``archived_at`` and the audit fields.
- Lock, unlock, archive and restore are actions of the page owner or a project
  admin. Other members get the same 400 the archive endpoint returns; the
  DELETE forms (unlock, restore) are refused by the page permission class
  with 403.
"""

from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.app.serializers import PageDetailSerializer
from plane.db.models import Page, Project, ProjectMember, ProjectPage, User, WorkspaceMember


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield


def _pages_url(slug, project_id):
    return f"/api/workspaces/{slug}/projects/{project_id}/pages/"


def _page_url(slug, project_id, page_id, suffix=""):
    return f"{_pages_url(slug, project_id)}{page_id}/{suffix}"


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Pages Project", identifier="PP", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return project


def _member(workspace, project, workspace_role=15, project_role=15):
    unique_id = uuid4().hex[:8]
    user = User.objects.create(email=f"member-{unique_id}@plane.so", username=f"member_{unique_id}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=workspace_role)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=project_role)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


def _page(workspace, project, owner, **fields):
    page = Page.objects.create(workspace=workspace, owned_by=owner, access=Page.PUBLIC_ACCESS, name="Page", **fields)
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page


@pytest.mark.contract
@pytest.mark.django_db
class TestPageSystemFieldsReadOnly:
    def test_update_ignores_lock_flag(self, workspace, project, create_user):
        client, _ = _member(workspace, project)
        page = _page(workspace, project, create_user)

        response = client.patch(
            _page_url(workspace.slug, project.id, page.id), {"name": "Renamed", "is_locked": True}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        page.refresh_from_db()
        assert page.name == "Renamed"
        assert page.is_locked is False

    def test_update_ignores_archive_date(self, workspace, project, create_user):
        client, _ = _member(workspace, project)
        page = _page(workspace, project, create_user)

        response = client.patch(
            _page_url(workspace.slug, project.id, page.id), {"archived_at": "2020-01-01"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        page.refresh_from_db()
        assert page.archived_at is None

    def test_update_cannot_restore_an_archived_page(self, workspace, project, create_user):
        client, _ = _member(workspace, project)
        archived_at = timezone.now().date()
        page = _page(workspace, project, create_user, archived_at=archived_at)

        response = client.patch(_page_url(workspace.slug, project.id, page.id), {"archived_at": None}, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data
        page.refresh_from_db()
        assert page.archived_at == archived_at

    def test_create_ignores_lock_flag_and_archive_date(self, workspace, project):
        client, _ = _member(workspace, project)

        response = client.post(
            _pages_url(workspace.slug, project.id),
            {"name": "New", "is_locked": True, "archived_at": "2020-01-01"},
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        page = Page.objects.get(pk=response.data["id"])
        assert page.is_locked is False
        assert page.archived_at is None

    def test_serializer_does_not_accept_system_fields(self, workspace, project, create_user):
        _, user = _member(workspace, project)
        page = _page(workspace, project, create_user)

        serializer = PageDetailSerializer(
            page,
            data={
                "is_locked": True,
                "archived_at": "2020-01-01",
                "created_by": str(user.id),
                "updated_by": str(user.id),
                "created_at": "2020-01-01T00:00:00Z",
                "updated_at": "2020-01-01T00:00:00Z",
            },
            partial=True,
        )

        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data == {}


@pytest.mark.contract
@pytest.mark.django_db
class TestPageLockOwnerOrAdmin:
    def test_member_cannot_lock_someone_elses_page(self, workspace, project, create_user):
        client, _ = _member(workspace, project)
        page = _page(workspace, project, create_user)

        response = client.post(_page_url(workspace.slug, project.id, page.id, "lock/"))

        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
        page.refresh_from_db()
        assert page.is_locked is False

    def test_member_cannot_unlock_someone_elses_page(self, workspace, project, create_user):
        client, _ = _member(workspace, project)
        page = _page(workspace, project, create_user, is_locked=True)

        response = client.delete(_page_url(workspace.slug, project.id, page.id, "lock/"))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        page.refresh_from_db()
        assert page.is_locked is True

    def test_member_cannot_restore_someone_elses_page(self, workspace, project, create_user):
        client, _ = _member(workspace, project)
        page = _page(workspace, project, create_user, archived_at=timezone.now().date())

        response = client.delete(_page_url(workspace.slug, project.id, page.id, "archive/"))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        page.refresh_from_db()
        assert page.archived_at is not None

    def test_owner_can_lock_and_unlock(self, workspace, project):
        client, user = _member(workspace, project)
        page = _page(workspace, project, user)
        url = _page_url(workspace.slug, project.id, page.id, "lock/")

        assert client.post(url).status_code == status.HTTP_204_NO_CONTENT
        page.refresh_from_db()
        assert page.is_locked is True

        assert client.delete(url).status_code == status.HTTP_204_NO_CONTENT
        page.refresh_from_db()
        assert page.is_locked is False

    def test_admin_can_lock_archive_and_restore_someone_elses_page(self, session_client, workspace, project):
        _, user = _member(workspace, project)
        page = _page(workspace, project, user)
        lock_url = _page_url(workspace.slug, project.id, page.id, "lock/")
        archive_url = _page_url(workspace.slug, project.id, page.id, "archive/")

        assert session_client.post(lock_url).status_code == status.HTTP_204_NO_CONTENT
        page.refresh_from_db()
        assert page.is_locked is True

        assert session_client.delete(lock_url).status_code == status.HTTP_204_NO_CONTENT
        page.refresh_from_db()
        assert page.is_locked is False

        assert session_client.post(archive_url).status_code == status.HTTP_200_OK
        page.refresh_from_db()
        assert page.archived_at is not None

        assert session_client.delete(archive_url).status_code == status.HTTP_204_NO_CONTENT
        page.refresh_from_db()
        assert page.archived_at is None
