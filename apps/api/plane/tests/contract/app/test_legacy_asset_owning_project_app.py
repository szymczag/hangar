# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The owning project of an asset stored without a project.

Older rows bound to a work item or a comment carry no ``project_id``. Such an
asset belongs to the project of the work item or comment it is bound to, and it
is read and changed under that project's rules: active membership first (a
workspace admin included), the restricted-guest rule, then the role rules.
Having uploaded it, or administering the workspace, is not enough on its own.
An asset bound to no work item or comment keeps the workspace-level rule.

FORK.md row 266.
"""

from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.app.permissions import ROLE
from plane.db.models import (
    FileAsset,
    Issue,
    IssueComment,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.utils.file_asset_permissions import can_mutate_file_asset, can_read_file_asset
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION


def _user(workspace, label, role=ROLE.MEMBER.value):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"{label}-{uid}@plane.so", username=f"{label}_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    return user


def _join(project, user, role=ROLE.MEMBER.value, is_active=True):
    ProjectMember.objects.create(
        project=project, workspace=project.workspace, member=user, role=role, is_active=is_active
    )


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _legacy_asset(*, workspace, creator, issue=None, comment=None):
    """An uploaded asset bound to a work item or comment but stored without a project."""
    entity_type = (
        FileAsset.EntityTypeContext.COMMENT_DESCRIPTION if comment else FileAsset.EntityTypeContext.ISSUE_DESCRIPTION
    )
    asset = FileAsset(
        attributes={"name": "legacy.png", "type": "image/png", "size": 24},
        asset=f"{workspace.id}/{uuid4().hex}-legacy.png",
        size=24,
        workspace=workspace,
        project=None,
        issue=issue,
        comment=comment,
        created_by=creator,
        entity_type=entity_type,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
    )
    asset.save(disable_auto_set_user=True)
    return asset


@pytest.fixture
def people(db, workspace, create_user):
    return {
        "uploader": _user(workspace, "uploader"),
        "member": _user(workspace, "member"),
        "project_admin": _user(workspace, "padmin"),
        "guest": _user(workspace, "guest", role=ROLE.GUEST.value),
        # create_user owns the workspace and is a workspace admin, not a project member.
        "workspace_admin": create_user,
    }


@pytest.fixture
def project(db, workspace, people):
    project = Project.objects.create(
        name="Legacy assets", identifier=f"L{uuid4().hex[:4]}", workspace=workspace, guest_view_all_features=False
    )
    _join(project, people["uploader"])
    _join(project, people["member"])
    _join(project, people["project_admin"], role=ROLE.ADMIN.value)
    _join(project, people["guest"], role=ROLE.GUEST.value)
    return project


@pytest.fixture
def issue(db, workspace, project, people):
    state = State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    issue = Issue.objects.create(name="Legacy work item", workspace=workspace, project=project, state=state)
    Issue.objects.filter(pk=issue.pk).update(created_by=people["uploader"])
    issue.refresh_from_db()
    return issue


@pytest.fixture(params=["issue", "comment"])
def asset(request, workspace, project, issue, people):
    if request.param == "issue":
        return _legacy_asset(workspace=workspace, creator=people["uploader"], issue=issue)
    comment = IssueComment.objects.create(
        issue=issue, project=project, workspace=workspace, comment_html="<p>c</p>", actor=people["uploader"]
    )
    return _legacy_asset(workspace=workspace, creator=people["uploader"], comment=comment)


def _revoke(project, user):
    ProjectMember.objects.filter(project=project, member=user).update(is_active=False)


def _refused(response):
    return response.status_code in {status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND}


@pytest.mark.contract
@pytest.mark.django_db
class TestLegacyAssetOwningProject:
    def test_active_member_reads(self, asset, people):
        user = people["member"]
        assert can_read_file_asset(user_id=user.id, asset=asset)
        assert asset.is_project_accessible_to(user)

    def test_active_member_does_not_change_another_users_asset(self, asset, people):
        assert not can_mutate_file_asset(user_id=people["member"].id, asset=asset)

    def test_uploader_and_project_admin_change_it(self, asset, people):
        assert can_mutate_file_asset(user_id=people["uploader"].id, asset=asset)
        assert can_mutate_file_asset(user_id=people["project_admin"].id, asset=asset)

    def test_uploader_removed_from_the_project_neither_reads_nor_changes_it(self, asset, project, people):
        user = people["uploader"]
        _revoke(project, user)
        assert not can_read_file_asset(user_id=user.id, asset=asset)
        assert not can_mutate_file_asset(user_id=user.id, asset=asset)
        assert not asset.is_project_accessible_to(user)

    def test_workspace_admin_outside_the_project_neither_reads_nor_changes_it(self, asset, people):
        user = people["workspace_admin"]
        assert not can_read_file_asset(user_id=user.id, asset=asset)
        assert not can_mutate_file_asset(user_id=user.id, asset=asset)
        assert not asset.is_project_accessible_to(user)

    def test_workspace_admin_in_the_project_changes_it(self, asset, project, people):
        user = people["workspace_admin"]
        _join(project, user)
        assert can_read_file_asset(user_id=user.id, asset=asset)
        assert can_mutate_file_asset(user_id=user.id, asset=asset)

    def test_restricted_guest_of_a_hidden_work_item_neither_reads_nor_changes_it(self, asset, people):
        user = people["guest"]
        assert not can_read_file_asset(user_id=user.id, asset=asset)
        assert not can_mutate_file_asset(user_id=user.id, asset=asset)
        assert not asset.is_project_accessible_to(user)

    def test_removed_uploader_is_refused_over_http(self, asset, project, workspace, people):
        user = people["uploader"]
        _revoke(project, user)
        client = _client(user)
        url = f"/api/assets/v2/workspaces/{workspace.slug}/{asset.id}/"

        assert _refused(client.get(url))
        assert _refused(client.delete(url))
        asset.refresh_from_db()
        assert asset.is_deleted is False

        FileAsset.all_objects.filter(pk=asset.pk).update(is_deleted=True)
        restore = client.post(f"/api/assets/v2/workspaces/{workspace.slug}/restore/{asset.id}/")
        assert restore.status_code == status.HTTP_404_NOT_FOUND
        assert FileAsset.all_objects.get(pk=asset.pk).is_deleted is True

    def test_workspace_admin_outside_the_project_is_refused_over_http(self, asset, workspace, people):
        client = _client(people["workspace_admin"])
        url = f"/api/assets/v2/workspaces/{workspace.slug}/{asset.id}/"

        assert _refused(client.get(url))
        assert _refused(client.delete(url))
        asset.refresh_from_db()
        assert asset.is_deleted is False


@pytest.mark.contract
@pytest.mark.django_db
def test_asset_bound_to_nothing_keeps_the_workspace_rule(workspace, people):
    """No work item or comment to take a project from: the uploader and a
    workspace admin keep access, another member does not."""
    asset = _legacy_asset(workspace=workspace, creator=people["uploader"])

    assert can_read_file_asset(user_id=people["uploader"].id, asset=asset)
    assert can_mutate_file_asset(user_id=people["uploader"].id, asset=asset)
    assert can_read_file_asset(user_id=people["workspace_admin"].id, asset=asset)
    assert can_mutate_file_asset(user_id=people["workspace_admin"].id, asset=asset)
    assert not can_read_file_asset(user_id=people["member"].id, asset=asset)
    assert not can_mutate_file_asset(user_id=people["member"].id, asset=asset)
    assert asset.is_project_accessible_to(people["member"])
