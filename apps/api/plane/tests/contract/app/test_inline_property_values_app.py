# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Custom property values written with the work item they belong to.

The web dialog used to create a work item first and write its property values
in a second call, so a failed or skipped second call left a work item without
its required values. The create endpoints the web client uses now take the
values inline as ``property_values`` and write them in the same transaction:
the work item exists with its required values, or not at all.

Sending ``property_values`` opts in to the check. A client that leaves the key
out keeps the old contract, so existing clients, imports and the v1 API work
unchanged.
"""

from unittest import mock
from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from rest_framework.exceptions import ValidationError

from plane.app.serializers import IssueCreateSerializer
from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.db.models import (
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
from plane.ext.models import IssueProperty, IssuePropertyOption, IssuePropertyValue
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION


@pytest.fixture(autouse=True)
def _no_background_tasks():
    with (
        mock.patch("plane.app.views.issue.base.issue_activity"),
        mock.patch("plane.app.views.issue.base.model_activity"),
        mock.patch("plane.app.views.issue.base.issue_description_version_task"),
        mock.patch("plane.app.views.issue.base.base_host", return_value="http://testserver"),
        mock.patch("plane.app.views.workspace.draft.issue_activity"),
        mock.patch("plane.app.views.workspace.draft.base_host", return_value="http://testserver"),
        mock.patch("plane.db.mixins.soft_delete_related_objects"),
    ):
        yield


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Inline", identifier="INL", workspace=workspace, created_by=create_user)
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
def other_type(db, workspace, project):
    issue_type = IssueType.objects.create(workspace=workspace, name="Incident")
    ProjectIssueType.objects.create(project=project, issue_type=issue_type)
    return issue_type


@pytest.fixture
def required_prop(db, workspace, default_type):
    return IssueProperty.objects.create(
        workspace=workspace, issue_type=default_type, display_name="Customer", property_type="text", is_required=True
    )


@pytest.fixture
def select_prop(db, workspace, default_type):
    return IssueProperty.objects.create(
        workspace=workspace, issue_type=default_type, display_name="Tier", property_type="select"
    )


@pytest.fixture
def foreign_prop(db, workspace, other_type):
    return IssueProperty.objects.create(
        workspace=workspace, issue_type=other_type, display_name="Severity", property_type="text"
    )


def _issues_url(workspace, project):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/"


def _create(client, workspace, project, payload):
    return client.post(_issues_url(workspace, project), payload, format="json")


def _client_for(workspace, project, *, workspace_role, project_role):
    user = User.objects.create(email=f"m-{uuid4().hex[:8]}@hangar.test", username=uuid4().hex)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=workspace_role, is_active=True)
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=project_role, is_active=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


@pytest.mark.contract
@pytest.mark.django_db
class TestInlinePropertyValuesOnCreate:
    def test_valid_values_are_written_with_the_work_item(
        self, session_client, workspace, project, default_type, required_prop, select_prop
    ):
        option = IssuePropertyOption.objects.create(workspace=workspace, property=select_prop, name="Gold")

        response = _create(
            session_client,
            workspace,
            project,
            {
                "name": "Inline",
                "property_values": {str(required_prop.id): ["Acme"], str(select_prop.id): [str(option.id)]},
            },
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        issue = Issue.objects.get(pk=response.data["id"])
        assert issue.type_id == default_type.id
        assert IssuePropertyValue.objects.get(issue=issue, property=required_prop).value_text == "Acme"
        assert IssuePropertyValue.objects.get(issue=issue, property=select_prop).value_option_id == option.id

    def test_a_missing_required_value_creates_nothing(self, session_client, workspace, project, required_prop):
        response = _create(session_client, workspace, project, {"name": "Missing", "property_values": {}})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Customer" in str(response.data["property_values"])
        assert not Issue.objects.filter(project=project, name="Missing").exists()

    def test_an_empty_required_value_creates_nothing(self, session_client, workspace, project, required_prop):
        response = _create(
            session_client, workspace, project, {"name": "Blank", "property_values": {str(required_prop.id): [""]}}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Issue.objects.filter(project=project, name="Blank").exists()

    def test_a_property_of_another_type_is_refused(
        self, session_client, workspace, project, required_prop, foreign_prop
    ):
        response = _create(
            session_client,
            workspace,
            project,
            {
                "name": "Foreign",
                "property_values": {str(required_prop.id): ["Acme"], str(foreign_prop.id): ["High"]},
            },
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Unknown properties" in str(response.data["property_values"])
        assert not Issue.objects.filter(project=project, name="Foreign").exists()
        assert not IssuePropertyValue.objects.filter(property=foreign_prop).exists()

    def test_the_type_is_resolved_by_the_server_not_by_the_values(
        self, session_client, workspace, project, other_type, required_prop, foreign_prop
    ):
        # Asking for the other type makes the default type's property foreign.
        response = _create(
            session_client,
            workspace,
            project,
            {"name": "Typed", "type_id": str(other_type.id), "property_values": {str(required_prop.id): ["Acme"]}},
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Issue.objects.filter(project=project, name="Typed").exists()

    def test_an_invalid_value_rolls_back_the_work_item(
        self, session_client, workspace, project, required_prop, select_prop
    ):
        response = _create(
            session_client,
            workspace,
            project,
            {
                "name": "Invalid",
                "property_values": {str(required_prop.id): ["Acme"], str(select_prop.id): [str(uuid4())]},
            },
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Tier" in str(response.data["property_values"])
        assert not Issue.objects.filter(project=project, name="Invalid").exists()
        assert not IssuePropertyValue.objects.filter(property=required_prop).exists()

    def test_a_failure_while_writing_values_leaves_no_work_item(
        self, session_client, workspace, project, required_prop
    ):
        # The values are written, then the step after them fails: the work item
        # and the values written so far go together.
        with (
            mock.patch("plane.ext.services.property_values.sync_trainer_assignees", side_effect=RuntimeError("boom")),
            mock.patch("plane.app.views.base.log_exception"),
        ):
            response = _create(
                session_client,
                workspace,
                project,
                {"name": "Rolled back", "property_values": {str(required_prop.id): ["Acme"]}},
            )

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert not Issue.all_objects.filter(project=project, name="Rolled back").exists()
        assert not IssuePropertyValue.objects.filter(property=required_prop).exists()

    def test_a_project_guest_cannot_create_with_values(self, workspace, project, required_prop):
        _, client = _client_for(workspace, project, workspace_role=15, project_role=5)

        response = _create(
            client, workspace, project, {"name": "Guest", "property_values": {str(required_prop.id): ["Acme"]}}
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not Issue.objects.filter(project=project, name="Guest").exists()
        assert not IssuePropertyValue.objects.filter(property=required_prop).exists()

    def test_a_client_that_sends_no_values_keeps_the_old_contract(
        self, session_client, workspace, project, required_prop
    ):
        # Compatibility: without property_values the required check is not
        # applied at create time, exactly as before.
        response = _create(session_client, workspace, project, {"name": "Legacy"})

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert not IssuePropertyValue.objects.filter(issue_id=response.data["id"]).exists()


@pytest.mark.contract
@pytest.mark.django_db
class TestEffectiveTypeBeforeValidation:
    def test_a_default_epic_type_cannot_take_a_parent(self, session_client, workspace, project, create_user):
        epic_type = IssueType.objects.create(workspace=workspace, name="Initiative", is_epic=True)
        ProjectIssueType.objects.create(project=project, issue_type=epic_type, is_default=True)
        parent = Issue.objects.create(name="Parent", project=project, workspace=workspace, type=epic_type)

        response = _create(session_client, workspace, project, {"name": "Child", "parent_id": str(parent.id)})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "parent_id" in response.data
        assert not Issue.objects.filter(project=project, name="Child").exists()

    def test_the_default_type_is_applied_at_validation(self, workspace, project, default_type):
        serializer = IssueCreateSerializer(
            data={"name": "Validated"},
            context={"project_id": project.id, "workspace_id": workspace.id, "default_assignee_id": None},
        )

        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["type"] == default_type


@pytest.mark.contract
@pytest.mark.django_db
class TestOptIn:
    def test_endpoints_that_do_not_opt_in_do_not_accept_values(self, project, workspace):
        context = {"project_id": project.id, "workspace_id": workspace.id, "default_assignee_id": None}

        assert "property_values" not in IssueCreateSerializer(context=context).fields
        assert "property_values" in IssueCreateSerializer(context={**context, "property_values_actor": object()}).fields

    def test_an_update_never_accepts_values(self, project, workspace, default_type):
        issue = Issue.objects.create(name="Existing", project=project, workspace=workspace, type=default_type)
        context = {"project_id": project.id, "workspace_id": workspace.id, "property_values_actor": object()}

        assert "property_values" not in IssueCreateSerializer(issue, context=context).fields


def _draft(project, author):
    draft = DraftIssue(name="Draft", project=project, workspace=project.workspace, description_html="<p></p>")
    draft.save(created_by_id=author.id)
    DraftIssue.objects.filter(pk=draft.pk).update(type=None)
    return draft


def _convert(client, workspace, draft, payload):
    return client.post(f"/api/workspaces/{workspace.slug}/draft-to-issue/{draft.id}/", payload, format="json")


@pytest.mark.contract
@pytest.mark.django_db
class TestInlinePropertyValuesOnDraftMove:
    def test_the_values_are_written_with_the_converted_work_item(
        self, session_client, workspace, project, create_user, default_type, required_prop
    ):
        draft = _draft(project, create_user)

        response = _convert(
            session_client,
            workspace,
            draft,
            {"name": "Draft", "property_values": {str(required_prop.id): ["Acme"]}},
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert str(response.data["type_id"]) == str(default_type.id)
        assert IssuePropertyValue.objects.get(issue_id=response.data["id"], property=required_prop).value_text == "Acme"
        assert not DraftIssue.objects.filter(pk=draft.id).exists()

    def test_a_missing_required_value_keeps_the_draft(
        self, session_client, workspace, project, create_user, required_prop
    ):
        draft = _draft(project, create_user)

        response = _convert(session_client, workspace, draft, {"name": "Draft", "property_values": {}})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "property_values" in response.data
        assert DraftIssue.objects.filter(pk=draft.id).exists()
        assert not Issue.objects.filter(project=project, name="Draft").exists()

    def test_a_property_of_another_type_keeps_the_draft(
        self, session_client, workspace, project, create_user, required_prop, foreign_prop
    ):
        draft = _draft(project, create_user)

        response = _convert(
            session_client,
            workspace,
            draft,
            {
                "name": "Draft",
                "property_values": {str(required_prop.id): ["Acme"], str(foreign_prop.id): ["High"]},
            },
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert DraftIssue.objects.filter(pk=draft.id).exists()
        assert not IssuePropertyValue.objects.filter(property=foreign_prop).exists()


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftMoveIsOneUnit:
    def test_a_failure_after_the_work_item_is_written_keeps_the_draft(
        self, session_client, workspace, project, create_user, default_type, required_prop
    ):
        draft = _draft(project, create_user)

        # The images are rebound after the work item, its values and the
        # cycle/module rows are written; failing there must undo all of it.
        with (
            mock.patch(
                "plane.app.views.workspace.draft.bind_embedded_pending_assets", side_effect=RuntimeError("boom")
            ),
            mock.patch("plane.app.views.base.log_exception"),
            mock.patch("plane.app.views.workspace.draft.issue_activity") as issue_activity,
        ):
            response = _convert(
                session_client,
                workspace,
                draft,
                {"name": "Draft", "property_values": {str(required_prop.id): ["Acme"]}},
            )

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert DraftIssue.objects.filter(pk=draft.id).exists()
        assert not Issue.all_objects.filter(project=project, name="Draft").exists()
        assert not IssuePropertyValue.objects.filter(property=required_prop).exists()
        issue_activity.delay.assert_not_called()

    def test_activity_is_queued_only_once_the_move_commits(
        self, session_client, workspace, project, create_user, default_type, django_capture_on_commit_callbacks
    ):
        draft = _draft(project, create_user)

        with mock.patch("plane.app.views.workspace.draft.issue_activity") as issue_activity:
            with django_capture_on_commit_callbacks(execute=False) as callbacks:
                response = _convert(session_client, workspace, draft, {"name": "Draft"})
            assert response.status_code == status.HTTP_201_CREATED, response.data
            issue_activity.delay.assert_not_called()
            for callback in callbacks:
                callback()

        issue_activity.delay.assert_called_once()
        assert issue_activity.delay.call_args.kwargs["type"] == "issue.activity.created"


@pytest.fixture
def multi_select_prop(db, workspace, default_type):
    return IssueProperty.objects.create(
        workspace=workspace,
        issue_type=default_type,
        display_name="Regions",
        property_type="multi_select",
        is_multi=True,
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestValueSpellings:
    def test_one_option_spelled_several_ways_is_one_value(
        self, session_client, workspace, project, required_prop, multi_select_prop
    ):
        option = IssuePropertyOption.objects.create(workspace=workspace, property=multi_select_prop, name="EU")
        spellings = [str(option.id), str(option.id).upper(), option.id.hex, option.id.hex.upper()]

        response = _create(
            session_client,
            workspace,
            project,
            {
                "name": "Spelled",
                "property_values": {str(required_prop.id): ["Acme"], str(multi_select_prop.id): spellings},
            },
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        rows = IssuePropertyValue.objects.filter(issue_id=response.data["id"], property=multi_select_prop)
        assert [row.value_option_id for row in rows] == [option.id]

    def test_the_values_endpoint_accepts_the_same_spellings(
        self, session_client, workspace, project, default_type, required_prop, multi_select_prop
    ):
        option = IssuePropertyOption.objects.create(workspace=workspace, property=multi_select_prop, name="EU")
        issue = Issue.objects.create(name="Existing", project=project, workspace=workspace, type=default_type)

        response = session_client.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue.id}/property-values/",
            {str(required_prop.id): ["Acme"], str(multi_select_prop.id): [str(option.id).upper(), option.id.hex]},
            format="json",
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        assert IssuePropertyValue.objects.filter(issue=issue, property=multi_select_prop).count() == 1

    def test_an_unparsable_id_is_a_400(self, session_client, workspace, project, required_prop, multi_select_prop):
        response = _create(
            session_client,
            workspace,
            project,
            {
                "name": "Garbled",
                "property_values": {str(required_prop.id): ["Acme"], str(multi_select_prop.id): ["not-an-id"]},
            },
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Regions" in str(response.data["property_values"])
        assert not Issue.objects.filter(project=project, name="Garbled").exists()

    def test_a_whitespace_only_required_value_is_missing(self, session_client, workspace, project, required_prop):
        response = _create(
            session_client, workspace, project, {"name": "Spaces", "property_values": {str(required_prop.id): ["  \t"]}}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Customer" in str(response.data["property_values"])
        assert not Issue.objects.filter(project=project, name="Spaces").exists()

    def test_text_with_nul_is_refused(self, session_client, workspace, project, required_prop):
        response = _create(
            session_client,
            workspace,
            project,
            {"name": "Nul", "property_values": {str(required_prop.id): ["Ac\x00me"]}},
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Issue.objects.filter(project=project, name="Nul").exists()


@pytest.mark.contract
@pytest.mark.django_db
class TestValidationWritesNothing:
    def test_validating_in_a_project_without_types_provisions_nothing(self, workspace, project):
        before = (IssueType.objects.count(), ProjectIssueType.objects.count())
        serializer = IssueCreateSerializer(
            data={"name": "Untyped project"},
            context={"project_id": project.id, "workspace_id": workspace.id, "default_assignee_id": None},
        )

        assert serializer.is_valid(), serializer.errors
        assert "type" not in serializer.validated_data
        assert (IssueType.objects.count(), ProjectIssueType.objects.count()) == before

    def test_create_provisions_the_task_type_and_uses_it(self, session_client, workspace, project):
        response = _create(session_client, workspace, project, {"name": "First", "property_values": {}})

        assert response.status_code == status.HTTP_201_CREATED, response.data
        task_type = IssueType.objects.get(workspace=workspace, system_key=IssueType.SystemKey.TASK)
        assert str(response.data["type_id"]) == str(task_type.id)


def _draft_image(draft, owner):
    asset = FileAsset(
        attributes={"name": "pasted.png", "type": "image/png", "size": 10},
        asset=f"{draft.workspace_id}/{uuid4().hex}-pasted.png",
        size=10,
        workspace=draft.workspace,
        project_id=draft.project_id,
        draft_issue=draft,
        entity_type=FileAsset.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
    )
    asset.save(created_by_id=owner.id)
    return asset


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftRemovalAfterCommit:
    def test_the_draft_cascade_is_queued_only_once_the_move_commits(
        self, session_client, workspace, project, create_user, default_type, django_capture_on_commit_callbacks
    ):
        draft = _draft(project, create_user)

        with mock.patch("plane.app.views.workspace.draft.soft_delete_related_objects") as cascade:
            with django_capture_on_commit_callbacks(execute=False) as callbacks:
                response = _convert(session_client, workspace, draft, {"name": "Draft"})
            assert response.status_code == status.HTTP_201_CREATED, response.data
            # The draft is marked deleted in the transaction, the cascade waits.
            assert DraftIssue.all_objects.get(pk=draft.pk).deleted_at is not None
            cascade.delay.assert_not_called()
            for callback in callbacks:
                callback()

        cascade.delay.assert_called_once_with("db", "draftissue", draft.pk, using=None)

    def test_images_stay_bound_to_the_work_item_after_the_cascade(
        self, session_client, workspace, project, create_user, default_type, django_capture_on_commit_callbacks
    ):
        draft = _draft(project, create_user)
        image = _draft_image(draft, create_user)

        with mock.patch("plane.app.views.workspace.draft.soft_delete_related_objects") as cascade:
            # The worker, run synchronously once the move has committed.
            cascade.delay.side_effect = soft_delete_related_objects
            with django_capture_on_commit_callbacks(execute=True):
                response = _convert(session_client, workspace, draft, {"name": "Draft"})

        assert response.status_code == status.HTTP_201_CREATED, response.data
        cascade.delay.assert_called_once()
        image = FileAsset.all_objects.get(pk=image.pk)
        assert str(image.issue_id) == str(response.data["id"])
        assert image.draft_issue_id is None
        assert image.deleted_at is None
        assert image.entity_type == FileAsset.EntityTypeContext.ISSUE_DESCRIPTION


@pytest.mark.contract
@pytest.mark.django_db
class TestTypeRulesAtCreate:
    def _validated(self, workspace, project, data):
        serializer = IssueCreateSerializer(
            data=data,
            context={"project_id": project.id, "workspace_id": workspace.id, "default_assignee_id": None},
        )
        assert serializer.is_valid(), serializer.errors
        return serializer

    def test_a_type_deactivated_after_validation_is_refused(self, workspace, project, default_type):
        serializer = self._validated(workspace, project, {"name": "Late"})
        IssueType.objects.filter(pk=default_type.pk).update(is_active=False)

        with pytest.raises(ValidationError) as excinfo:
            serializer.save()

        assert "type_id" in excinfo.value.detail
        assert not Issue.objects.filter(project=project, name="Late").exists()

    def test_a_type_turned_epic_after_validation_cannot_take_a_parent(self, workspace, project, default_type):
        parent = Issue.objects.create(name="Parent", project=project, workspace=workspace, type=default_type)
        serializer = self._validated(workspace, project, {"name": "Child", "parent_id": str(parent.id)})
        IssueType.objects.filter(pk=default_type.pk).update(is_epic=True)

        with pytest.raises(ValidationError) as excinfo:
            serializer.save()

        assert "parent_id" in excinfo.value.detail
        assert not Issue.objects.filter(project=project, name="Child").exists()


@pytest.fixture
def date_prop(db, workspace, default_type):
    return IssueProperty.objects.create(
        workspace=workspace, issue_type=default_type, display_name="Due", property_type="date"
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestImpossibleDates:
    @pytest.mark.parametrize("value", ["2020-02-30", "2020-13-01T10:00:00"])
    def test_an_impossible_date_is_a_400_on_create(
        self, session_client, workspace, project, required_prop, date_prop, value
    ):
        response = _create(
            session_client,
            workspace,
            project,
            {"name": "Dated", "property_values": {str(required_prop.id): ["Acme"], str(date_prop.id): [value]}},
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Due" in str(response.data["property_values"])
        assert not Issue.objects.filter(project=project, name="Dated").exists()

    @pytest.mark.parametrize("value", ["2020-02-30", "2020-13-01T10:00:00"])
    def test_an_impossible_date_is_a_400_on_the_values_endpoint(
        self, session_client, workspace, project, default_type, required_prop, date_prop, value
    ):
        issue = Issue.objects.create(name="Existing", project=project, workspace=workspace, type=default_type)

        response = session_client.post(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue.id}/property-values/",
            {str(required_prop.id): ["Acme"], str(date_prop.id): [value]},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not IssuePropertyValue.objects.filter(issue=issue).exists()
