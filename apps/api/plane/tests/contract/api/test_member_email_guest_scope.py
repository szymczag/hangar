# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for email scoping on the v1 project member endpoints.

GET /api/v1/workspaces/<slug>/projects/<project_id>/members/
GET /api/v1/workspaces/<slug>/projects/<project_id>/project-members/
GET /api/v1/workspaces/<slug>/projects/<project_id>/members/<pk>/
GET /api/v1/workspaces/<slug>/projects/<project_id>/project-members-lite/

Member email addresses are returned only to active workspace members with a
role above guest, decided by the caller's workspace role, not their project
role. A caller always gets their own. The project member list and member detail return active members only.
"""

from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import APIToken, Project, ProjectMember, User, WorkspaceMember

LIST_ROUTES = ["members", "project-members", "project-members-lite"]
GUEST = 5
MEMBER = 15


def _url(project, route):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/{route}/"


def _members(response):
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data["results"] if isinstance(response.data, dict) else response.data


def _project_user(project, role, is_active=True, workspace_role=None):
    unique_id = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{unique_id}@plane.so", username=f"user_{unique_id}")
    WorkspaceMember.objects.create(
        workspace=project.workspace, member=user, role=role if workspace_role is None else workspace_role
    )
    ProjectMember.objects.create(
        project=project, member=user, workspace=project.workspace, role=role, is_active=is_active
    )
    return user


def _client_for(user):
    token = APIToken.objects.create(user=user, label="Member email scope", token=f"token-{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Members Project", identifier="MP", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return project


@pytest.fixture
def guest(project):
    return _project_user(project, role=GUEST)


@pytest.fixture
def member(project):
    return _project_user(project, role=MEMBER)


@pytest.mark.contract
@pytest.mark.django_db
class TestMemberEmailGuestScope:
    @pytest.mark.parametrize("route", LIST_ROUTES)
    def test_guest_gets_only_own_member_email(self, project, guest, member, create_user, route):
        members = _members(_client_for(guest).get(_url(project, route)))

        assert {str(item["id"]) for item in members} == {str(guest.id), str(member.id), str(create_user.id)}
        for item in members:
            if str(item["id"]) == str(guest.id):
                assert item["email"] == guest.email
            else:
                assert "email" not in item
            assert "display_name" in item

    def test_guest_gets_no_email_on_member_detail(self, project, guest, create_user):
        membership = ProjectMember.objects.get(project=project, member=create_user)

        response = _client_for(guest).get(_url(project, f"members/{membership.id}"))

        assert response.status_code == status.HTTP_200_OK, response.data
        assert "email" not in response.data
        assert str(response.data["id"]) == str(create_user.id)

    def test_guest_gets_own_email_on_member_detail(self, project, guest):
        membership = ProjectMember.objects.get(project=project, member=guest)

        response = _client_for(guest).get(_url(project, f"members/{membership.id}"))

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["email"] == guest.email

    @pytest.mark.parametrize("route", LIST_ROUTES)
    def test_member_gets_member_emails(self, project, guest, member, create_user, route):
        members = _members(_client_for(member).get(_url(project, route)))

        assert {item["email"] for item in members} == {guest.email, member.email, create_user.email}

    def test_member_gets_email_on_member_detail(self, project, member, create_user):
        membership = ProjectMember.objects.get(project=project, member=create_user)

        response = _client_for(member).get(_url(project, f"members/{membership.id}"))

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["email"] == create_user.email

    @pytest.mark.parametrize("route", LIST_ROUTES)
    def test_removed_workspace_member_gets_no_emails(self, project, member, route):
        WorkspaceMember.objects.filter(workspace=project.workspace, member=member).update(is_active=False)
        client = _client_for(member)

        for item in _members(client.get(_url(project, route))):
            if str(item["id"]) == str(member.id):
                assert item["email"] == member.email
            else:
                assert "email" not in item

    @pytest.mark.parametrize("route", ["members", "project-members"])
    def test_removed_member_is_not_listed(self, api_key_client, project, create_user, route):
        removed = _project_user(project, role=MEMBER, is_active=False)

        members = _members(api_key_client.get(_url(project, route)))

        ids = [str(item["id"]) for item in members]
        assert ids == [str(create_user.id)]
        assert str(removed.id) not in ids

    @pytest.mark.parametrize("route", LIST_ROUTES)
    def test_workspace_member_who_is_project_guest_gets_emails(self, project, create_user, route):
        project_guest = _project_user(project, role=GUEST, workspace_role=MEMBER)

        members = _members(_client_for(project_guest).get(_url(project, route)))

        assert {item["email"] for item in members} == {project_guest.email, create_user.email}

    def test_removed_member_detail_is_not_found(self, api_key_client, project):
        removed = _project_user(project, role=MEMBER, is_active=False)
        membership = ProjectMember.objects.get(project=project, member=removed)

        response = api_key_client.get(_url(project, f"members/{membership.id}"))

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "email" not in response.data
