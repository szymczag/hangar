# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Deleting a work item only takes down the sub-work items its deleter may delete.

Members can set the parent of any work item and may delete the ones they created, and deleting an
item soft-deletes its whole sub-work-item tree. A member could therefore nest other people's work
items under their own and delete them all with one DELETE.
"""

from unittest import mock
from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.celery import app as celery_app
from plane.db.models import (
    Intake,
    IntakeIssue,
    Issue,
    IssueActivity,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.utils.issue_delete import delete_work_item


@pytest.fixture
def commit_callbacks(django_capture_on_commit_callbacks):
    """The cascade is queued on commit and the test transaction never commits: run it after the request."""
    return django_capture_on_commit_callbacks


@pytest.fixture(autouse=True)
def _run_cascade_in_process():
    """The delete cascade is a Celery task; run it in-process and keep the activity task out."""
    original = (celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates)
    celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates = True, True
    with (
        mock.patch("plane.app.views.issue.base.issue_activity"),
        mock.patch("plane.api.views.issue.issue_activity"),
    ):
        yield
    celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates = original


@pytest.fixture
def project(db, workspace):
    return Project.objects.create(name="Delete", identifier="DEL", workspace=workspace)


@pytest.fixture
def state(project):
    return State.objects.create(
        name="Todo", group="backlog", default=True, project=project, workspace=project.workspace
    )


def make_user(workspace, project, role):
    unique = uuid4().hex[:8]
    user = User.objects.create(email=f"u-{unique}@plane.so", username=f"u_{unique}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role)
    return user


def make_issue(project, state, creator, parent=None):
    issue = Issue.objects.create(name="Item", project=project, workspace=project.workspace, state=state, parent=parent)
    # created_by is reset from the request user on save
    Issue.objects.filter(id=issue.id).update(created_by=creator)
    return issue


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def delete_url(project, issue):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/{issue.id}/"


def alive(issue):
    return Issue.objects.filter(id=issue.id).exists()


@pytest.mark.contract
@pytest.mark.django_db
class TestIssueDeleteSubIssueScope:
    def test_member_delete_keeps_other_peoples_sub_issues(self, commit_callbacks, workspace, project, state):
        attacker = make_user(workspace, project, role=15)
        victim = make_user(workspace, project, role=15)
        mine = make_issue(project, state, attacker)
        own_child = make_issue(project, state, attacker, parent=mine)
        foreign = make_issue(project, state, victim, parent=mine)
        foreign_under_own = make_issue(project, state, victim, parent=own_child)
        foreign_child = make_issue(project, state, victim, parent=foreign)

        with commit_callbacks(execute=True):
            response = client_for(attacker).delete(delete_url(project, mine))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not alive(mine) and not alive(own_child)
        for kept in (foreign, foreign_under_own, foreign_child):
            assert alive(kept)
        assert Issue.objects.get(id=foreign.id).parent_id is None
        assert Issue.objects.get(id=foreign_under_own.id).parent_id is None
        assert Issue.objects.get(id=foreign_child.id).parent_id == foreign.id

    def test_admin_delete_still_removes_the_sub_issues(self, commit_callbacks, workspace, project, state):
        admin = make_user(workspace, project, role=20)
        author = make_user(workspace, project, role=15)
        parent = make_issue(project, state, author)
        child = make_issue(project, state, author, parent=parent)

        with commit_callbacks(execute=True):
            response = client_for(admin).delete(delete_url(project, parent))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not alive(parent) and not alive(child)

    def test_v1_creator_delete_keeps_other_peoples_sub_issues(
        self, commit_callbacks, api_key_client, create_user, workspace, project, state
    ):
        ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=15)
        victim = make_user(workspace, project, role=15)
        mine = make_issue(project, state, create_user)
        foreign = make_issue(project, state, victim, parent=mine)

        with commit_callbacks(execute=True):
            response = api_key_client.delete(
                f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/issues/{mine.id}/"
            )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not alive(mine) and alive(foreign)


@pytest.fixture
def _no_epic_activity():
    with mock.patch("plane.ext.views.epic.issue_activity"):
        yield


@pytest.mark.contract
@pytest.mark.django_db
class TestDeleteSubIssueScopeOtherRoutes:
    """The same rule on the intake and epic delete routes, which also cascade to sub-work items."""

    def _intake_issue(self, project, state, creator):
        intake = Intake.objects.create(name="Intake", project=project, workspace=project.workspace, is_default=True)
        issue = make_issue(project, state, creator)
        IntakeIssue.objects.create(intake=intake, issue=issue, project=project, workspace=project.workspace)
        return issue

    def test_member_intake_delete_keeps_other_peoples_sub_issues(self, commit_callbacks, workspace, project, state):
        attacker = make_user(workspace, project, role=15)
        victim = make_user(workspace, project, role=15)
        mine = self._intake_issue(project, state, attacker)
        foreign = make_issue(project, state, victim, parent=mine)

        with commit_callbacks(execute=True):
            response = client_for(attacker).delete(
                f"/api/workspaces/{workspace.slug}/projects/{project.id}/intake-issues/{mine.id}/"
            )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not alive(mine) and alive(foreign)
        assert Issue.objects.get(id=foreign.id).parent_id is None

    def test_v1_member_intake_delete_keeps_other_peoples_sub_issues(
        self, commit_callbacks, api_key_client, create_user, workspace, project, state
    ):
        Project.objects.filter(id=project.id).update(intake_view=True)
        WorkspaceMember.objects.filter(workspace=workspace, member=create_user).update(role=15)
        ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=15)
        victim = make_user(workspace, project, role=15)
        mine = self._intake_issue(project, state, create_user)
        foreign = make_issue(project, state, victim, parent=mine)

        with commit_callbacks(execute=True):
            response = api_key_client.delete(
                f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/intake-issues/{mine.id}/"
            )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not alive(mine) and alive(foreign)

    def test_admin_intake_delete_still_removes_the_sub_issues(self, commit_callbacks, workspace, project, state):
        admin = make_user(workspace, project, role=20)
        author = make_user(workspace, project, role=15)
        parent = self._intake_issue(project, state, author)
        child = make_issue(project, state, author, parent=parent)

        with commit_callbacks(execute=True):
            response = client_for(admin).delete(
                f"/api/workspaces/{workspace.slug}/projects/{project.id}/intake-issues/{parent.id}/"
            )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not alive(parent) and not alive(child)

    def test_member_epic_delete_keeps_other_peoples_sub_issues(
        self, commit_callbacks, session_client, workspace, project, state, create_user, _no_epic_activity
    ):
        ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
        base = f"/api/workspaces/{workspace.slug}/projects/{project.id}"
        assert (
            session_client.patch(f"{base}/epic-settings/", {"is_epic_enabled": True}, format="json").status_code == 200
        )
        epic_id = session_client.post(f"{base}/epics/", {"name": "Rock"}, format="json").data["id"]
        attacker = make_user(workspace, project, role=15)
        victim = make_user(workspace, project, role=15)
        Issue.objects.filter(id=epic_id).update(created_by=attacker)
        epic = Issue.objects.get(id=epic_id)
        own = make_issue(project, state, attacker, parent=epic)
        foreign = make_issue(project, state, victim, parent=epic)

        with commit_callbacks(execute=True):
            response = client_for(attacker).delete(f"{base}/epics/{epic_id}/")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not alive(epic) and not alive(own)
        assert alive(foreign)
        assert Issue.objects.get(id=foreign.id).parent_id is None


@pytest.mark.contract
@pytest.mark.django_db
class TestDetachRecordsAndAtomicity:
    def test_detached_item_records_parent_activity_and_updated_at(self, commit_callbacks, workspace, project, state):
        attacker = make_user(workspace, project, role=15)
        victim = make_user(workspace, project, role=15)
        mine = make_issue(project, state, attacker)
        foreign = make_issue(project, state, victim, parent=mine)
        before = Issue.objects.get(id=foreign.id).updated_at

        with commit_callbacks(execute=True):
            response = client_for(attacker).delete(delete_url(project, mine))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        foreign = Issue.objects.get(id=foreign.id)
        assert foreign.updated_at > before
        assert foreign.updated_by_id == attacker.id
        activity = IssueActivity.objects.get(issue_id=foreign.id, field="parent")
        assert activity.actor_id == attacker.id
        assert activity.old_identifier == mine.id
        assert activity.old_value == f"{project.identifier}-{mine.sequence_id}"
        assert activity.new_identifier is None

    def test_failed_delete_keeps_sub_items_attached(self, workspace, project, state):
        attacker = make_user(workspace, project, role=15)
        victim = make_user(workspace, project, role=15)
        mine = make_issue(project, state, attacker)
        foreign = make_issue(project, state, victim, parent=mine)

        with mock.patch.object(Issue, "save", side_effect=RuntimeError("save failed")):
            with pytest.raises(RuntimeError):
                delete_work_item(Issue.objects.get(id=mine.id), attacker.id, keep_others_sub_issues=True)

        assert alive(mine)
        assert Issue.objects.get(id=foreign.id).parent_id == mine.id
        assert not IssueActivity.objects.filter(issue_id=foreign.id, field="parent").exists()

    def test_cascade_waits_for_the_outer_commit(self, commit_callbacks, workspace, project, state):
        author = make_user(workspace, project, role=15)
        issue = make_issue(project, state, author)

        with mock.patch("plane.utils.issue_delete.soft_delete_related_objects") as cascade:
            with commit_callbacks(execute=False) as callbacks:
                delete_work_item(Issue.objects.get(id=issue.id), author.id, keep_others_sub_issues=True)
                cascade.delay.assert_not_called()
            assert len(callbacks) == 1
            callbacks[0]()
            cascade.delay.assert_called_once_with("db", "issue", issue.id)
