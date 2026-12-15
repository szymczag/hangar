# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for email scoping on every v1 response that includes users.

A user object in a v1 response carries ``email`` only when the caller is an
active member above guest of the URL's workspace, or when it is the caller's
own record. This holds for every ``expand=`` path, whatever the field is
called (``assignees``, ``created_by``, ``updated_by``, ``actor``,
``owned_by``, ``members``, ``project_lead``, ``default_assignee``).
"""

from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    APIToken,
    Cycle,
    Issue,
    IssueActivity,
    IssueAssignee,
    IssueComment,
    IssueLink,
    Label,
    Module,
    ModuleIssue,
    ModuleMember,
    CycleIssue,
    Intake,
    IntakeIssue,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)

ADMIN, MEMBER, GUEST = 20, 15, 5
USER_KEYS = {"id", "first_name", "last_name", "avatar", "avatar_url", "display_name"}


def _make_user(workspace, project, role, workspace_role=None):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"expand-{uid}@plane.so", username=f"expand_{uid}")
    WorkspaceMember.objects.create(
        workspace=workspace, member=user, role=role if workspace_role is None else workspace_role
    )
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role, is_active=True)
    return user


def _client_for(user):
    token = APIToken.objects.create(user=user, label="Expand email scope", token=f"token-{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def _saved(obj, by):
    obj.updated_by = by
    obj.save(created_by_id=by.id)
    return obj


def _user_objects(payload):
    """Every user object anywhere in a response body."""
    found = []
    if isinstance(payload, dict):
        if USER_KEYS <= set(payload):
            found.append(payload)
        for value in payload.values():
            found.extend(_user_objects(value))
    elif isinstance(payload, list):
        for value in payload:
            found.extend(_user_objects(value))
    return found


@pytest.fixture
def setup(db, workspace, create_user):
    project = Project.objects.create(
        name="Expand Project",
        identifier="EXP",
        workspace=workspace,
        guest_view_all_features=True,
        intake_view=True,
        project_lead=create_user,
        default_assignee=create_user,
        created_by=create_user,
        updated_by=create_user,
    )
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=ADMIN)
    guest = _make_user(workspace, project, GUEST)
    member = _make_user(workspace, project, MEMBER)

    state = _saved(State(name="Todo", project=project, workspace=workspace, group="backlog", default=True), create_user)
    issue = _saved(Issue(name="Expand", workspace=workspace, project=project, state=state), create_user)
    for assignee in (create_user, member, guest):
        IssueAssignee.objects.create(issue=issue, assignee=assignee, project=project, workspace=workspace)
    comment = _saved(
        IssueComment(workspace=workspace, project=project, issue=issue, comment_html="<p>hi</p>", actor=create_user),
        create_user,
    )
    activity = _saved(
        IssueActivity(workspace=workspace, project=project, issue=issue, actor=create_user, verb="created"),
        create_user,
    )
    _saved(IssueLink(workspace=workspace, project=project, issue=issue, url="https://example.com"), create_user)
    _saved(Label(workspace=workspace, project=project, name="Bug"), create_user)
    cycle = _saved(Cycle(name="Cycle", workspace=workspace, project=project, owned_by=create_user), create_user)
    _saved(CycleIssue(cycle=cycle, issue=issue, workspace=workspace, project=project), create_user)
    module = _saved(Module(name="Module", workspace=workspace, project=project), create_user)
    ModuleMember.objects.create(module=module, member=create_user, workspace=workspace, project=project)
    _saved(ModuleIssue(module=module, issue=issue, workspace=workspace, project=project), create_user)

    intake = Intake.objects.create(name="Intake", project=project, workspace=workspace, is_default=True)
    reported = _saved(Issue(name="Reported", workspace=workspace, project=project, state=state), create_user)
    intake_issue = IntakeIssue(
        intake=intake, issue=reported, project=project, workspace=workspace, source_email="reporter@example.com"
    )
    _saved(intake_issue, create_user)

    base = f"/api/v1/workspaces/{workspace.slug}"
    proj = f"{base}/projects/{project.id}"
    item = f"{proj}/work-items/{issue.id}"
    return {
        "guest": guest,
        "member": member,
        "admin": create_user,
        "intake_urls": [f"{proj}/intake-issues/", f"{proj}/intake-issues/{reported.id}/"],
        "routes": [
            (f"{proj}/work-items/", "assignees,created_by,updated_by,project,state"),
            (f"{item}/", "assignees,created_by,updated_by,project,state"),
            (f"{proj}/issues/", "assignees,created_by,updated_by"),
            (f"{proj}/issues/{issue.id}/", "assignees,created_by,updated_by"),
            (f"{base}/work-items/{project.identifier}-{issue.sequence_id}/", "assignees,created_by,updated_by"),
            (f"{item}/comments/", "actor,created_by,updated_by"),
            (f"{item}/comments/{comment.id}/", "actor,created_by,updated_by"),
            (f"{item}/activities/", "actor,created_by"),
            (f"{item}/activities/{activity.id}/", "actor,created_by"),
            (f"{item}/links/", "created_by,updated_by"),
            (f"{proj}/labels/", "created_by,updated_by"),
            (f"{proj}/states/", "created_by,updated_by"),
            (f"{base}/projects/", "created_by,updated_by,project_lead,default_assignee"),
            (f"{proj}/", "created_by,updated_by,project_lead,default_assignee"),
            (f"{proj}/cycles/", "owned_by,created_by"),
            (f"{proj}/cycles/{cycle.id}/", "owned_by,created_by"),
            (f"{proj}/cycles/{cycle.id}/cycle-issues/", "assignees,created_by"),
            (f"{proj}/modules/", "members,created_by"),
            (f"{proj}/modules/{module.id}/", "members,created_by"),
            (f"{proj}/modules/{module.id}/module-issues/", "assignees,created_by"),
        ],
    }


def _responses(client, routes):
    for url, expand in routes:
        response = client.get(url, {"expand": expand})
        assert response.status_code == status.HTTP_200_OK, (url, response.status_code, response.data)
        users = _user_objects(response.data)
        assert users, f"{url} with expand={expand} returned no user objects"
        yield url, users


@pytest.mark.contract
@pytest.mark.django_db
class TestExpandEmailGuestScope:
    def test_guest_gets_no_email_except_their_own(self, setup):
        guest = setup["guest"]
        for url, users in _responses(_client_for(guest), setup["routes"]):
            others = [user for user in users if str(user["id"]) != str(guest.id)]
            assert others, f"{url} returned only the caller"
            for user in others:
                assert "email" not in user, f"{url} returned the email of {user['id']}"
                assert "display_name" in user

    def test_guest_sees_own_email_among_assignees(self, setup):
        guest = setup["guest"]
        work_item_routes = [route for route in setup["routes"] if "assignees" in route[1]]
        for url, users in _responses(_client_for(guest), work_item_routes):
            own = [user for user in users if str(user["id"]) == str(guest.id)]
            assert own, f"{url} did not list the caller as an assignee"
            assert all(user["email"] == guest.email for user in own), url

    @pytest.mark.parametrize("caller", ["member", "admin"])
    def test_member_and_admin_get_emails(self, setup, caller):
        expected = {str(setup[key].id): setup[key].email for key in ("guest", "member", "admin")}
        for url, users in _responses(_client_for(setup[caller]), setup["routes"]):
            for user in users:
                assert user.get("email") == expected[str(user["id"])], url

    def test_removed_workspace_member_gets_no_emails(self, setup):
        member = setup["member"]
        client = _client_for(member)
        # The project membership keeps the routes reachable; the email
        # decision follows the workspace membership alone.
        WorkspaceMember.objects.filter(member=member).update(is_active=False)
        for url, users in _responses(client, setup["routes"][:2]):
            for user in users:
                if str(user["id"]) != str(member.id):
                    assert "email" not in user, url

    def test_workspace_member_who_is_project_guest_gets_emails(self, setup, workspace):
        project = Project.objects.get(identifier="EXP", workspace=workspace)
        project_guest = _make_user(workspace, project, GUEST, workspace_role=MEMBER)
        url, expand = setup["routes"][0]

        users = _user_objects(_client_for(project_guest).get(url, {"expand": expand}).data)

        assert users
        assert all("email" in user for user in users)

    def test_intake_source_email_hidden_from_guest(self, setup):
        for url in setup["intake_urls"]:
            response = _client_for(setup["guest"]).get(url)
            assert response.status_code == status.HTTP_200_OK, (url, response.data)
            body = str(response.data)
            assert "reporter@example.com" not in body, url
            assert "source_email" not in body, url

    @pytest.mark.parametrize("caller", ["member", "admin"])
    def test_intake_source_email_shown_to_member_and_admin(self, setup, caller):
        for url in setup["intake_urls"]:
            response = _client_for(setup[caller]).get(url)
            assert response.status_code == status.HTTP_200_OK, (url, response.data)
            assert "reporter@example.com" in str(response.data), url
