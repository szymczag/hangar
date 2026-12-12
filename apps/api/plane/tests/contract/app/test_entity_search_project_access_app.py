# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Entity search (``query_type=project``) only finds projects the caller may
see: those they are an active member of, plus public ones when they are a
workspace member above guest.

A deactivated or soft-deleted project membership does not count, and a workspace guest does
not discover public projects they have not joined. Both rules hold for the
workspace-wide search and for the project-scoped one.
"""

from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, WorkspaceMember

SEARCH_URL = "/api/workspaces/{slug}/entity-search/"
PRIVATE, PUBLIC = 0, 2


def _make_client(workspace, role):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


def _project(workspace, owner, name, identifier, network):
    project = Project.objects.create(name=name, identifier=identifier, workspace=workspace, network=network)
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    return project


@pytest.fixture
def home(db, workspace, create_user):
    """A private project every test caller is an active member of, used as the
    scope of the project-scoped search."""
    return _project(workspace, create_user, "Home Base", "HOME", PRIVATE)


@pytest.fixture
def secret(db, workspace, create_user):
    return _project(workspace, create_user, "Secret Findme", "SECR", PRIVATE)


@pytest.fixture
def public(db, workspace, create_user):
    return _project(workspace, create_user, "Public Findme", "PUBL", PUBLIC)


def _found(client, workspace, project_scope=None):
    params = {"query": "Findme", "query_type": "project", "count": 20}
    if project_scope is not None:
        params["project_id"] = str(project_scope.id)
    response = client.get(SEARCH_URL.format(slug=workspace.slug), params)
    assert response.status_code == status.HTTP_200_OK, response.data
    return {str(row["id"]) for row in response.data["project"]}


def _join(user, workspace, project, role, is_active=True):
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role, is_active=is_active)


@pytest.mark.contract
@pytest.mark.django_db
class TestEntitySearchProjectAccess:
    def test_removed_member_does_not_find_secret_project(self, workspace, home, secret):
        user, client = _make_client(workspace, role=15)
        _join(user, workspace, home, role=15)
        _join(user, workspace, secret, role=15, is_active=False)
        assert str(secret.id) not in _found(client, workspace)
        assert str(secret.id) not in _found(client, workspace, project_scope=home)

    def test_soft_deleted_membership_does_not_find_secret_project(self, workspace, home, secret):
        user, client = _make_client(workspace, role=15)
        _join(user, workspace, home, role=15)
        _join(user, workspace, secret, role=15)
        ProjectMember.objects.filter(project=secret, member=user).update(deleted_at=timezone.now())
        assert str(secret.id) not in _found(client, workspace)
        assert str(secret.id) not in _found(client, workspace, project_scope=home)

    def test_active_member_finds_secret_project(self, workspace, home, secret):
        user, client = _make_client(workspace, role=15)
        _join(user, workspace, home, role=15)
        _join(user, workspace, secret, role=15)
        assert str(secret.id) in _found(client, workspace)
        assert str(secret.id) in _found(client, workspace, project_scope=home)

    def test_workspace_guest_does_not_find_unjoined_public_project(self, workspace, home, public):
        user, client = _make_client(workspace, role=5)
        _join(user, workspace, home, role=5)
        assert _found(client, workspace) == set()
        assert _found(client, workspace, project_scope=home) == set()

    def test_workspace_guest_finds_public_project_they_joined(self, workspace, home, public):
        user, client = _make_client(workspace, role=5)
        _join(user, workspace, home, role=5)
        _join(user, workspace, public, role=5)
        assert _found(client, workspace) == {str(public.id)}

    def test_workspace_member_finds_unjoined_public_project(self, workspace, home, secret, public):
        user, client = _make_client(workspace, role=15)
        _join(user, workspace, home, role=15)
        assert _found(client, workspace) == {str(public.id)}
        assert _found(client, workspace, project_scope=home) == {str(public.id)}
