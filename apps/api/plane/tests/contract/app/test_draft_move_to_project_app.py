# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Moving a workspace draft to its project, in the order the web dialog uses.

The dialog sends the draft as the drafts API returned it, overlaid with the
form, to ``draft-to-issue``, leaving out an empty ``type_id``. Only then does it
write the custom property values, against the id the conversion returned. A
draft is not a work item, so the values endpoint has nothing to write under the
draft's id. These tests pin the server behaviour that order depends on.
"""

from unittest import mock
from uuid import uuid4

import pytest
from rest_framework import status

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    Cycle,
    CycleIssue,
    DraftIssue,
    FileAsset,
    Issue,
    IssueType,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.db.models.issue_type import ProjectIssueType
from plane.ext.models import IssueProperty, IssuePropertyValue
from plane.utils.file_asset_permissions import bind_embedded_pending_assets
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION

DESCRIPTION = FileAsset.EntityTypeContext.ISSUE_DESCRIPTION


@pytest.fixture(autouse=True)
def _no_activity():
    with (
        mock.patch("plane.app.views.workspace.draft.issue_activity"),
        mock.patch("plane.app.views.workspace.draft.base_host", return_value="http://testserver"),
        mock.patch("plane.db.mixins.soft_delete_related_objects"),
    ):
        yield


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Moves", identifier="MOV", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20, is_active=True)
    State.objects.create(
        name="Todo", group="unstarted", color="#fff", project=project, workspace=workspace, default=True
    )
    return project


@pytest.fixture
def default_type(db, workspace, project):
    issue_type = IssueType.objects.create(workspace=workspace, name="Request")
    ProjectIssueType.objects.create(project=project, issue_type=issue_type, is_default=True)
    return issue_type


@pytest.fixture
def required_prop(db, workspace, default_type):
    return IssueProperty.objects.create(
        workspace=workspace, issue_type=default_type, display_name="Customer", property_type="text", is_required=True
    )


def _pending_image(owner, project):
    asset = FileAsset(
        attributes={"name": "pasted.png", "type": "image/png", "size": 10},
        asset=f"{project.workspace_id}/{uuid4().hex}-pasted.png",
        size=10,
        workspace=project.workspace,
        project_id=project.id,
        entity_type=DESCRIPTION,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
    )
    asset.save(created_by_id=owner.id)
    return asset


def _untyped_draft(project, author, description_html="<p></p>"):
    draft = DraftIssue(name="Draft", project=project, workspace=project.workspace, description_html=description_html)
    draft.save(created_by_id=author.id)
    DraftIssue.objects.filter(pk=draft.pk).update(type=None)
    return draft


def _draft_as_the_dialog_has_it(client, workspace, draft):
    response = client.get(f"/api/workspaces/{workspace.slug}/draft-issues/{draft.id}/")
    assert response.status_code == status.HTTP_200_OK, response.data
    return dict(response.data)


def _convert(client, workspace, draft, payload):
    return client.post(f"/api/workspaces/{workspace.slug}/draft-to-issue/{draft.id}/", payload, format="json")


def _values_url(workspace, project, issue_id):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue_id}/property-values/"


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftMoveToProject:
    def test_the_dialogs_payload_converts_and_the_values_land_on_the_new_work_item(
        self, session_client, workspace, project, create_user, default_type, required_prop
    ):
        image = _pending_image(create_user, project)
        html = f'<p>see</p><image-component src="{image.id}"></image-component>'
        draft = _untyped_draft(project, create_user, html)
        payload = _draft_as_the_dialog_has_it(session_client, workspace, draft)
        assert payload.get("type_id") is None
        payload.pop("type_id")

        response = _convert(session_client, workspace, draft, payload)

        assert response.status_code == status.HTTP_201_CREATED, response.data
        issue_id = response.data["id"]
        assert str(response.data["type_id"]) == str(default_type.id)
        assert str(response.data["project_id"]) == str(project.id)
        assert not DraftIssue.objects.filter(pk=draft.id).exists()
        image.refresh_from_db()
        assert str(image.issue_id) == str(issue_id)

        saved = session_client.post(
            _values_url(workspace, project, issue_id), {str(required_prop.id): ["Acme"]}, format="json"
        )

        assert saved.status_code == status.HTTP_204_NO_CONTENT, saved.data
        assert IssuePropertyValue.objects.filter(issue_id=issue_id, property=required_prop).count() == 1

    def test_a_draft_id_has_no_property_values(self, session_client, workspace, project, create_user, required_prop):
        draft = _untyped_draft(project, create_user)

        response = session_client.post(
            _values_url(workspace, project, draft.id), {str(required_prop.id): ["Acme"]}, format="json"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert DraftIssue.objects.filter(pk=draft.id).exists()

    def test_a_null_type_is_refused_so_the_dialog_leaves_it_out(
        self, session_client, workspace, project, create_user, default_type
    ):
        draft = _untyped_draft(project, create_user)

        response = _convert(session_client, workspace, draft, {"name": "Draft", "type_id": None})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "type_id" in response.data
        assert DraftIssue.objects.filter(pk=draft.id).exists()


def _member(workspace, project, role):
    user = User.objects.create(email=f"m-{uuid4().hex[:8]}@hangar.test", username=uuid4().hex)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=role, is_active=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftMoveRefusals:
    """The checks the move relies on still refuse the callers they should."""

    def test_a_project_guest_cannot_convert_their_draft(self, workspace, project, default_type):
        guest, client = _member(workspace, project, role=5)
        draft = _untyped_draft(project, guest)

        response = _convert(client, workspace, draft, {"name": "Draft"})

        assert response.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        assert DraftIssue.objects.filter(pk=draft.id).exists()
        assert not Issue.objects.filter(project=project, name="Draft").exists()

    def test_a_workspace_member_who_is_a_project_guest_cannot_convert(self, workspace, project, default_type):
        # The workspace-level decorator admits a workspace MEMBER, so the 403
        # comes from can_write_project alone: a project GUEST cannot create
        # work items there.
        user = User.objects.create(email=f"g-{uuid4().hex[:8]}@hangar.test", username=uuid4().hex)
        WorkspaceMember.objects.create(workspace=workspace, member=user, role=15, is_active=True)
        ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=5, is_active=True)
        client = APIClient()
        client.force_authenticate(user=user)
        draft = _untyped_draft(project, user)

        response = _convert(client, workspace, draft, {"name": "Draft"})

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert DraftIssue.objects.filter(pk=draft.id).exists()
        assert not Issue.objects.filter(project=project, name="Draft").exists()

    def test_a_member_cannot_convert_another_users_draft(self, workspace, project, create_user, default_type):
        _, client = _member(workspace, project, role=15)
        draft = _untyped_draft(project, create_user)

        response = _convert(client, workspace, draft, {"name": "Draft"})

        assert response.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        assert DraftIssue.objects.filter(pk=draft.id).exists()
        assert not Issue.objects.filter(project=project, name="Draft").exists()

    def test_a_project_guest_cannot_write_property_values(self, workspace, project, default_type, required_prop):
        _, client = _member(workspace, project, role=5)
        issue = Issue.objects.create(name="Typed", project=project, workspace=workspace, type=default_type)

        response = client.post(
            _values_url(workspace, project, issue.id), {str(required_prop.id): ["Acme"]}, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not IssuePropertyValue.objects.filter(issue=issue).exists()

    def test_property_values_refuse_a_work_item_under_another_project(
        self, session_client, workspace, project, create_user, default_type, required_prop
    ):
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(workspace=workspace, project=other, member=create_user, role=20, is_active=True)
        issue = Issue.objects.create(name="Typed", project=project, workspace=workspace, type=default_type)

        response = session_client.post(
            _values_url(workspace, other, issue.id), {str(required_prop.id): ["Acme"]}, format="json"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not IssuePropertyValue.objects.filter(issue=issue).exists()


def _delete_draft(draft):
    """What a concurrent request that moved or deleted the draft leaves."""
    now = timezone.now()
    DraftIssue.all_objects.filter(pk=draft.pk).update(deleted_at=now, updated_at=now)


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftMoveDoubleSubmit:
    """Two requests for one draft create one work item (FORK.md row 220).

    The draft row is locked and re-checked at the start of the move, and the
    final soft delete takes only a live draft and must take it. A real race
    needs two connections; these tests put the other request's write at each
    point the view can observe it.
    """

    def test_a_second_submit_after_the_first_is_refused_and_creates_nothing(
        self, session_client, workspace, project, create_user, default_type
    ):
        draft = _untyped_draft(project, create_user)

        first = _convert(session_client, workspace, draft, {"name": "Draft"})
        second = _convert(session_client, workspace, draft, {"name": "Draft"})

        assert first.status_code == status.HTTP_201_CREATED, first.data
        assert second.status_code == status.HTTP_404_NOT_FOUND
        assert Issue.all_objects.filter(project=project, name="Draft").count() == 1

    def test_the_draft_row_is_locked_before_the_work_item_is_written(
        self, session_client, workspace, project, create_user, default_type
    ):
        draft = _untyped_draft(project, create_user)

        with CaptureQueriesContext(connection) as queries:
            response = _convert(session_client, workspace, draft, {"name": "Draft"})

        assert response.status_code == status.HTTP_201_CREATED, response.data
        sql = [query["sql"] for query in queries.captured_queries]
        # FOR NO KEY UPDATE: plain FOR UPDATE would also block the KEY SHARE
        # lock a row referencing the draft takes, and could deadlock.
        assert not any(" FOR UPDATE" in q and '"draft_issues"' in q for q in sql)
        lock = next(i for i, q in enumerate(sql) if "FOR NO KEY UPDATE" in q and '"draft_issues"' in q)
        assert '"deleted_at" IS NULL' in sql[lock]
        first_insert = next(i for i, q in enumerate(sql) if q.startswith('INSERT INTO "issues"'))
        assert lock < first_insert

    def test_a_draft_deleted_after_the_read_is_refused_before_anything_is_written(
        self, session_client, workspace, project, create_user, default_type
    ):
        draft = _untyped_draft(project, create_user)

        # The permission check runs after the draft is read and before the
        # move: the other request commits its move in between.
        def check_then_lose_the_race(*args, **kwargs):
            _delete_draft(draft)
            return True

        with mock.patch("plane.app.views.workspace.draft.can_write_project", side_effect=check_then_lose_the_race):
            response = _convert(session_client, workspace, draft, {"name": "Draft"})

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.data == {"error": "Draft issue not found."}
        assert not Issue.all_objects.filter(project=project, name="Draft").exists()

    def test_a_draft_deleted_before_the_soft_delete_rolls_the_move_back(
        self, session_client, workspace, project, create_user, default_type
    ):
        cycle = Cycle.objects.create(name="Sprint", project=project, workspace=workspace, owned_by=create_user)
        image = _pending_image(create_user, project)
        draft = _untyped_draft(project, create_user, f'<image-component src="{image.id}"></image-component>')
        issues_before = set(Issue.all_objects.values_list("id", flat=True))

        # The draft disappears after the work item, its cycle and its images
        # are written, just before the move marks it deleted.
        def bind_then_lose_the_draft(**kwargs):
            bound = bind_embedded_pending_assets(**kwargs)
            _delete_draft(draft)
            return bound

        with (
            mock.patch(
                "plane.app.views.workspace.draft.bind_embedded_pending_assets", side_effect=bind_then_lose_the_draft
            ),
            mock.patch("plane.app.views.workspace.draft.issue_activity") as issue_activity,
            mock.patch("plane.app.views.workspace.draft.soft_delete_related_objects") as cascade,
        ):
            response = _convert(session_client, workspace, draft, {"name": "Draft", "cycle_id": str(cycle.id)})

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert set(Issue.all_objects.values_list("id", flat=True)) == issues_before
        assert not CycleIssue.all_objects.filter(cycle=cycle).exists()
        image.refresh_from_db()
        assert image.issue_id is None
        issue_activity.delay.assert_not_called()
        cascade.delay.assert_not_called()

    @pytest.mark.parametrize("change", ["edited", "moved"])
    def test_a_draft_changed_after_the_checks_is_refused_and_creates_nothing(
        self, session_client, workspace, project, create_user, default_type, change
    ):
        """The permission and cycle/module checks hold only for the draft they read."""
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(workspace=workspace, project=other, member=create_user, role=20, is_active=True)
        draft = _untyped_draft(project, create_user)

        def check_then_the_draft_changes(*args, **kwargs):
            if change == "edited":
                edited = DraftIssue.objects.get(pk=draft.pk)
                edited.description_html = "<p>edited</p>"
                edited.save()
            else:
                DraftIssue.objects.filter(pk=draft.pk).update(project=other)
            return True

        with mock.patch("plane.app.views.workspace.draft.can_write_project", side_effect=check_then_the_draft_changes):
            response = _convert(session_client, workspace, draft, {"name": "Draft"})

        assert response.status_code == status.HTTP_409_CONFLICT
        assert not Issue.all_objects.filter(name="Draft").exists()
        assert DraftIssue.objects.filter(pk=draft.pk).exists()
