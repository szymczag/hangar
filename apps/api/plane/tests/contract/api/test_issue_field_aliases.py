# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for the `state`, `parent` and `type` input aliases on v1 work items.

POST  /api/v1/workspaces/<slug>/projects/<project_id>/work-items/
PATCH /api/v1/workspaces/<slug>/projects/<project_id>/work-items/<pk>/
PUT   (external_id upsert, IssueDetailAPIEndpoint.put; not routed, called directly)

`state`, `parent` and `type` are accepted as input aliases of `state_id`,
`parent_id` and `type_id`, with the same validation. Sending both spellings
with different values is a 400 naming the field. Activity and webhook payloads
carry the `_id` field the alias set. Responses keep their shape.
"""

import json
from unittest import mock
from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIRequestFactory

from plane.api.views.issue import IssueDetailAPIEndpoint
from plane.db.models import Intake, IntakeIssue, Issue, Project, ProjectMember, State, Workspace
from plane.db.models.issue_type import ProjectIssueType
from plane.ext.services import ensure_project_system_types
from plane.ext.services.issue_types import ensure_project_workshop_type

PAIRS = [("state", "state_id"), ("parent", "parent_id"), ("type", "type_id")]


def _list_url(project):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/work-items/"


def _detail_url(project, issue):
    return f"{_list_url(project)}{issue.id}/"


def _state(project, name="Todo", default=False):
    return State.objects.create(
        name=name, project=project, workspace=project.workspace, group="backlog", default=default
    )


def _issue(project, state, name="Item", **extra):
    return Issue.objects.create(name=name, workspace=project.workspace, project=project, state=state, **extra)


def _make_project(workspace, user, identifier):
    project = Project.objects.create(name=f"Project {identifier}", identifier=identifier, workspace=workspace)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=20)
    return project


@pytest.fixture
def project(db, workspace, create_user):
    return _make_project(workspace, create_user, "AL")


@pytest.fixture
def types(project):
    """(task_type, epic_type), both linked to the project."""
    return ensure_project_system_types(project)


@pytest.fixture
def todo(project):
    return _state(project, "Todo", default=True)


@pytest.fixture
def done(project):
    return _state(project, "Done")


@pytest.fixture
def activity():
    with (
        mock.patch("plane.api.views.issue.issue_activity") as issue_activity,
        mock.patch("plane.api.views.issue.model_activity") as model_activity,
    ):
        yield issue_activity, model_activity


def _recorded(activity):
    issue_activity, model_activity = activity
    return (
        json.loads(issue_activity.delay.call_args.kwargs["requested_data"]),
        dict(model_activity.delay.call_args.kwargs["requested_data"]),
    )


def _value_for(field, *, state, parent, issue_type):
    return {"state": state, "parent": parent, "type": issue_type}[field]


@pytest.mark.contract
@pytest.mark.django_db
class TestAliasesTakeEffect:
    def test_patch_aliases_set_fields_and_are_recorded(
        self, api_key_client, project, types, todo, done, activity, django_capture_on_commit_callbacks
    ):
        _, epic_type = types
        issue = _issue(project, todo)

        with django_capture_on_commit_callbacks(execute=True):
            response = api_key_client.patch(
                _detail_url(project, issue), {"state": str(done.id), "type": str(epic_type.id)}, format="json"
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        issue.refresh_from_db()
        assert issue.state_id == done.id
        assert issue.type_id == epic_type.id
        # Response shape unchanged: the read-only names are still returned.
        assert str(response.data["state"]) == str(done.id)
        assert str(response.data["type"]) == str(epic_type.id)
        for recorded in _recorded(activity):
            assert str(recorded["state_id"]) == str(done.id)
            assert str(recorded["type_id"]) == str(epic_type.id)
            assert "state" not in recorded and "type" not in recorded

    def test_patch_parent_alias_sets_and_clears(
        self, api_key_client, project, types, todo, activity, django_capture_on_commit_callbacks
    ):
        parent = _issue(project, todo, "Parent")
        child = _issue(project, todo, "Child")

        with django_capture_on_commit_callbacks(execute=True):
            response = api_key_client.patch(_detail_url(project, child), {"parent": str(parent.id)}, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data
        child.refresh_from_db()
        assert child.parent_id == parent.id
        for recorded in _recorded(activity):
            assert str(recorded["parent_id"]) == str(parent.id)
            assert "parent" not in recorded

        with django_capture_on_commit_callbacks(execute=True):
            response = api_key_client.patch(_detail_url(project, child), {"parent": None}, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data
        child.refresh_from_db()
        assert child.parent_id is None
        for recorded in _recorded(activity):
            assert recorded["parent_id"] is None

    def test_post_aliases_set_fields_and_are_recorded(self, api_key_client, project, types, todo, done, activity):
        task_type, _ = types
        parent = _issue(project, todo, "Parent")

        response = api_key_client.post(
            _list_url(project),
            {"name": "New", "state": str(done.id), "parent": str(parent.id), "type": str(task_type.id)},
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = Issue.objects.get(pk=response.data["id"])
        assert (created.state_id, created.parent_id, created.type_id) == (done.id, parent.id, task_type.id)
        for recorded in _recorded(activity):
            assert str(recorded["state_id"]) == str(done.id)
            assert str(recorded["parent_id"]) == str(parent.id)
            assert not {"state", "parent", "type"} & set(recorded)

    def test_multipart_alias_sets_field(
        self, api_key_client, project, types, todo, done, activity, django_capture_on_commit_callbacks
    ):
        issue = _issue(project, todo)

        with django_capture_on_commit_callbacks(execute=True):
            response = api_key_client.patch(_detail_url(project, issue), {"state": str(done.id)}, format="multipart")

        assert response.status_code == status.HTTP_200_OK, response.data
        issue.refresh_from_db()
        assert issue.state_id == done.id
        issue_data, _ = _recorded(activity)
        assert issue_data["state_id"] == str(done.id)
        assert "state" not in issue_data


@pytest.mark.contract
@pytest.mark.django_db
class TestBothSpellings:
    @pytest.mark.parametrize("alias, field", PAIRS)
    def test_same_value_under_both_names(self, api_key_client, project, types, todo, done, activity, alias, field):
        _, epic_type = types
        parent = _issue(project, todo, "Parent")
        issue = _issue(project, todo)
        value = _value_for(alias, state=done.id, parent=parent.id, issue_type=epic_type.id)

        # The _id spelling is upper-case without hyphens: still the same UUID.
        response = api_key_client.patch(
            _detail_url(project, issue), {alias: str(value), field: value.hex.upper()}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        issue.refresh_from_db()
        assert getattr(issue, field) == value

    @pytest.mark.parametrize("alias, field", PAIRS)
    def test_conflicting_values_are_refused(self, api_key_client, project, types, todo, done, alias, field):
        task_type, epic_type = types
        parent = _issue(project, todo, "Parent")
        other_parent = _issue(project, todo, "Other parent")
        issue = _issue(project, todo)
        first, second = {
            "state": (todo.id, done.id),
            "parent": (parent.id, other_parent.id),
            "type": (task_type.id, epic_type.id),
        }[alias]

        response = api_key_client.patch(
            _detail_url(project, issue), {alias: str(first), field: str(second)}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert alias in response.data
        issue.refresh_from_db()
        assert issue.state_id == todo.id and issue.parent_id is None

    def test_null_under_both_names_clears(self, api_key_client, project, types, todo):
        parent = _issue(project, todo, "Parent")
        issue = _issue(project, todo, parent=parent)

        response = api_key_client.patch(_detail_url(project, issue), {"parent": None, "parent_id": None}, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data
        issue.refresh_from_db()
        assert issue.parent_id is None

    def test_null_against_a_value_is_refused(self, api_key_client, project, types, todo):
        parent = _issue(project, todo, "Parent")
        issue = _issue(project, todo, parent=parent)

        response = api_key_client.patch(
            _detail_url(project, issue), {"parent": None, "parent_id": str(parent.id)}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "parent" in response.data
        issue.refresh_from_db()
        assert issue.parent_id == parent.id


@pytest.mark.contract
@pytest.mark.django_db
class TestAliasValidation:
    @pytest.mark.parametrize("alias", ["state", "parent", "type"])
    @pytest.mark.parametrize("value", ["not-a-uuid", {"id": "x"}, [1], 7])
    def test_malformed_alias_is_a_400(self, api_key_client, project, types, todo, alias, value):
        issue = _issue(project, todo)

        response = api_key_client.patch(_detail_url(project, issue), {alias: value}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_state_from_another_project_is_refused(self, api_key_client, workspace, create_user, project, types, todo):
        other_state = _state(_make_project(workspace, create_user, "OT"), "Foreign")
        issue = _issue(project, todo)

        response = api_key_client.patch(_detail_url(project, issue), {"state": str(other_state.id)}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        issue.refresh_from_db()
        assert issue.state_id == todo.id

    def test_parent_from_another_project_is_refused(self, api_key_client, workspace, create_user, project, types, todo):
        other_project = _make_project(workspace, create_user, "OT")
        foreign_parent = _issue(other_project, _state(other_project), "Foreign")
        issue = _issue(project, todo)

        response = api_key_client.patch(_detail_url(project, issue), {"parent": str(foreign_parent.id)}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        issue.refresh_from_db()
        assert issue.parent_id is None

    def test_self_parent_is_refused(self, api_key_client, project, types, todo):
        issue = _issue(project, todo)

        response = api_key_client.patch(_detail_url(project, issue), {"parent": str(issue.id)}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        issue.refresh_from_db()
        assert issue.parent_id is None

    def test_cycle_is_refused(self, api_key_client, project, types, todo):
        top = _issue(project, todo, "Top")
        middle = _issue(project, todo, "Middle", parent=top)
        bottom = _issue(project, todo, "Bottom", parent=middle)

        response = api_key_client.patch(_detail_url(project, top), {"parent": str(bottom.id)}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        top.refresh_from_db()
        assert top.parent_id is None

    def test_epic_cannot_take_a_parent_through_the_alias(self, api_key_client, project, types, todo):
        _, epic_type = types
        parent = _issue(project, todo, "Parent")
        epic = _issue(project, todo, "Epic", type=epic_type)

        response = api_key_client.patch(_detail_url(project, epic), {"parent": str(parent.id)}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        epic.refresh_from_db()
        assert epic.parent_id is None

    def test_epic_type_and_parent_together_are_refused_on_create(self, api_key_client, project, types, todo):
        _, epic_type = types
        parent = _issue(project, todo, "Parent")

        response = api_key_client.post(
            _list_url(project),
            {"name": "Epic", "type": str(epic_type.id), "parent": str(parent.id)},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Issue.objects.filter(project=project, name="Epic").exists()

    def test_type_null_is_refused_like_type_id_null(self, api_key_client, project, types, todo):
        task_type, _ = types
        issue = _issue(project, todo, type=task_type)

        alias_response = api_key_client.patch(_detail_url(project, issue), {"type": None}, format="json")
        id_response = api_key_client.patch(_detail_url(project, issue), {"type_id": None}, format="json")

        assert alias_response.status_code == status.HTTP_400_BAD_REQUEST
        assert alias_response.data == id_response.data
        issue.refresh_from_db()
        assert issue.type_id == task_type.id

    def test_type_from_another_workspace_is_refused(self, api_key_client, create_user, project, types, todo):
        other_workspace = Workspace.objects.create(name="Other", owner=create_user, slug=f"other-{uuid4().hex[:6]}")
        other_project = Project.objects.create(name="Other", identifier="OW", workspace=other_workspace)
        _, foreign_epic = ensure_project_system_types(other_project)
        issue = _issue(project, todo)

        response = api_key_client.patch(_detail_url(project, issue), {"type": str(foreign_epic.id)}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        issue.refresh_from_db()
        assert issue.type_id != foreign_epic.id


@pytest.mark.contract
@pytest.mark.django_db
class TestDefaultEpicType:
    @pytest.fixture
    def epic_default(self, project, types):
        task_type, epic_type = types
        ProjectIssueType.objects.filter(project=project, issue_type=task_type).update(is_default=False)
        ProjectIssueType.objects.filter(project=project, issue_type=epic_type).update(is_default=True)
        return epic_type

    @pytest.mark.parametrize("parent_key", ["parent", "parent_id"])
    def test_default_epic_refuses_a_parent_on_create(self, api_key_client, project, epic_default, todo, parent_key):
        parent = _issue(project, todo, "Parent")

        response = api_key_client.post(_list_url(project), {"name": "New", parent_key: str(parent.id)}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Issue.objects.filter(project=project, name="New").exists()

    def test_default_epic_is_applied_without_a_parent(self, api_key_client, project, epic_default, todo, activity):
        response = api_key_client.post(_list_url(project), {"name": "New"}, format="json")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert Issue.objects.get(pk=response.data["id"]).type_id == epic_default.id


@pytest.mark.contract
@pytest.mark.django_db
class TestOtherDefaultTypes:
    def _make_default(self, project, issue_type):
        ProjectIssueType.objects.filter(project=project).update(is_default=False)
        ProjectIssueType.objects.filter(project=project, issue_type=issue_type).update(is_default=True)

    def test_non_epic_default_accepts_a_parent_on_create(self, api_key_client, project, types, todo, activity):
        task_type, _ = types
        parent = _issue(project, todo, "Parent")

        response = api_key_client.post(_list_url(project), {"name": "New", "parent": str(parent.id)}, format="json")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = Issue.objects.get(pk=response.data["id"])
        assert (created.type_id, created.parent_id) == (task_type.id, parent.id)

    def test_workshop_default_applies_the_workshop_rules_on_create(self, api_key_client, project, types, todo):
        self._make_default(project, ensure_project_workshop_type(project))

        response = api_key_client.post(_list_url(project), {"name": "Workshop"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "assignees" in response.data
        assert not Issue.objects.filter(project=project, name="Workshop").exists()


@pytest.mark.contract
@pytest.mark.django_db
class TestIntakeAlias:
    """The intake update path uses the same serializer: an alias change is
    applied and recorded under the field it set."""

    def test_intake_alias_change_is_recorded(
        self, api_key_client, project, types, todo, done, django_capture_on_commit_callbacks
    ):
        Project.objects.filter(pk=project.pk).update(intake_view=True)
        intake = Intake.objects.create(name="Intake", project=project, workspace=project.workspace, is_default=True)
        issue = _issue(project, todo, "Intake item")
        IntakeIssue.objects.create(intake=intake, issue=issue, project=project, workspace=project.workspace)
        url = f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{issue.id}/"

        with (
            mock.patch("plane.api.views.intake.issue_activity") as issue_activity,
            django_capture_on_commit_callbacks(execute=True),
        ):
            response = api_key_client.patch(url, {"issue": {"state": str(done.id)}}, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data
        issue.refresh_from_db()
        assert issue.state_id == done.id
        updated = [
            call.kwargs
            for call in issue_activity.delay.call_args_list
            if call.kwargs["type"] == "issue.activity.updated"
        ]
        assert len(updated) == 1
        recorded = json.loads(updated[0]["requested_data"])
        assert recorded["state_id"] == str(done.id)
        assert "state" not in recorded


@pytest.mark.contract
@pytest.mark.django_db
class TestPutUpsert:
    """PUT is not routed for v1 work items in Hangar; the view method is still
    held to the same rules, so it is called directly."""

    def _put(self, project, token, data):
        request = APIRequestFactory().put(_list_url(project), data, format="json", HTTP_X_API_KEY=token.token)
        view = IssueDetailAPIEndpoint.as_view(http_method_names=["put"])
        return view(request, slug=project.workspace.slug, project_id=project.id)

    def test_upsert_update_with_alias(
        self, api_token, project, types, todo, done, activity, django_capture_on_commit_callbacks
    ):
        issue = _issue(project, todo, external_id="ext-1", external_source="sync")

        with django_capture_on_commit_callbacks(execute=True):
            response = self._put(
                project, api_token, {"external_id": "ext-1", "external_source": "sync", "state": str(done.id)}
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        issue.refresh_from_db()
        assert issue.state_id == done.id
        for recorded in _recorded(activity):
            assert str(recorded["state_id"]) == str(done.id)
            assert "state" not in recorded

    def test_upsert_create_with_alias(
        self, api_token, project, types, todo, activity, django_capture_on_commit_callbacks
    ):
        parent = _issue(project, todo, "Parent")

        with django_capture_on_commit_callbacks(execute=True):
            response = self._put(
                project,
                api_token,
                {"name": "Synced", "external_id": "ext-2", "external_source": "sync", "parent": str(parent.id)},
            )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert Issue.objects.get(pk=response.data["id"]).parent_id == parent.id
        for recorded in _recorded(activity):
            assert str(recorded["parent_id"]) == str(parent.id)
            assert "parent" not in recorded

    def test_upsert_conflict_is_refused(self, api_token, project, types, todo, done):
        issue = _issue(project, todo, external_id="ext-3", external_source="sync")

        response = self._put(
            project,
            api_token,
            {"external_id": "ext-3", "external_source": "sync", "state": str(done.id), "state_id": str(todo.id)},
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "state" in response.data
        issue.refresh_from_db()
        assert issue.state_id == todo.id
