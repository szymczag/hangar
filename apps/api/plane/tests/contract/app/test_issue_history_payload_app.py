# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""History rows and comments name their work item without its description (#703)."""

import json
from uuid import uuid4

import pytest
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from plane.app.serializers import IssueActivitySerializer, IssueCommentSerializer, IssueFlatSerializer
from plane.db.models import (
    DeployBoard,
    FileAsset,
    Intake,
    IntakeIssue,
    Issue,
    IssueActivity,
    IssueComment,
    Project,
    ProjectMember,
    State,
)

ISSUE_DETAIL_KEYS = {
    "id",
    "name",
    "priority",
    "start_date",
    "target_date",
    "sequence_id",
    "sort_order",
    "is_draft",
}
FEEDS = ["activities", "comments", "merged", "user-activity", "my-activity"]


def _asset(entity_type, workspace, **kwargs):
    return FileAsset.objects.create(
        entity_type=entity_type, asset=f"{uuid4().hex}.png", size=1, workspace=workspace, **kwargs
    )


@pytest.fixture
def project(db, workspace, create_user):
    """A project, workspace and user that all show an uploaded picture."""
    create_user.avatar_asset = _asset(FileAsset.EntityTypeContext.USER_AVATAR, workspace)
    create_user.save()
    workspace.logo_asset = _asset(FileAsset.EntityTypeContext.WORKSPACE_LOGO, workspace)
    workspace.save()
    project = Project.objects.create(name="History", identifier="HST", workspace=workspace, created_by=create_user)
    project.cover_image_asset = _asset(FileAsset.EntityTypeContext.PROJECT_COVER, workspace, project=project)
    project.save()
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    State.objects.create(name="Todo", group="unstarted", project=project, workspace=workspace, default=True)
    return project


@pytest.fixture
def issue(project, create_user):
    issue = Issue(
        name="Item",
        project=project,
        workspace=project.workspace,
        description_html="<p>Secret body</p>",
        description_json={"type": "doc", "text": "Secret body"},
    )
    issue.save(created_by_id=create_user.id)
    # Its history also shows where it came from.
    scope = {"project": project, "workspace": project.workspace}
    intake = Intake.objects.create(name="Intake", **scope)
    IntakeIssue.objects.create(intake=intake, issue=issue, source="EMAIL", source_email="a@example.com", **scope)
    return issue


def _add_entries(issue, actor, count):
    scope = {"issue": issue, "project": issue.project, "workspace": issue.workspace, "actor": actor}
    for _ in range(count):
        IssueActivity.objects.create(verb="updated", field="priority", old_value="low", new_value="high", **scope)
        IssueComment.objects.create(comment_html="<p>hi</p>", **scope)


def _rows(client, issue, user, feed):
    slug = issue.workspace.slug
    history = f"/api/workspaces/{slug}/projects/{issue.project_id}/issues/{issue.id}/history/"
    url, params = {
        "activities": (history, {"activity_type": "issue-property"}),
        "comments": (history, {"activity_type": "issue-comment"}),
        "merged": (history, {}),
        "user-activity": (f"/api/workspaces/{slug}/user-activity/{user.id}/", {"per_page": 100}),
        "my-activity": ("/api/users/me/activities/", {"per_page": 100}),
    }[feed]
    with CaptureQueriesContext(connection) as queries:
        response = client.get(url, params)
    assert response.status_code == 200, response.data
    body = json.loads(response.content)
    return (body if isinstance(body, list) else body["results"]), queries.captured_queries


@pytest.mark.contract
class TestHistoryPayload:
    @pytest.mark.parametrize("feed", FEEDS)
    def test_the_number_of_queries_does_not_depend_on_the_length(self, session_client, create_user, issue, feed):
        _add_entries(issue, create_user, 2)
        _rows(session_client, issue, create_user, feed)  # one-off lookups are cached after this
        few, few_queries = _rows(session_client, issue, create_user, feed)
        _add_entries(issue, create_user, 18)
        many, many_queries = _rows(session_client, issue, create_user, feed)

        assert (len(few), len(many)) == ((4, 40) if feed == "merged" else (2, 20))
        assert len(many_queries) == len(few_queries)
        # The merged feed reads the activities and the comments.
        assert len(many_queries) <= (10 if feed == "merged" else 8)

    @pytest.mark.parametrize("feed", FEEDS)
    def test_the_description_is_neither_sent_nor_read(self, session_client, create_user, issue, feed):
        _add_entries(issue, create_user, 1)
        rows, queries = _rows(session_client, issue, create_user, feed)

        assert rows
        assert all(set(row["issue_detail"]) == ISSUE_DETAIL_KEYS for row in rows)
        assert "Secret body" not in json.dumps(rows)
        assert [query["sql"] for query in queries if '"issues"."description_' in query["sql"]] == []

    @pytest.mark.parametrize("deleted", [False, True])
    @pytest.mark.parametrize("feed", FEEDS)
    def test_pictures_keep_their_addresses(self, session_client, workspace, create_user, project, issue, feed, deleted):
        """Also those of a soft-deleted asset, which a related manager would hide."""
        _add_entries(issue, create_user, 1)
        ids = [create_user.avatar_asset_id, project.cover_image_asset_id, workspace.logo_asset_id]
        if deleted:
            FileAsset.all_objects.filter(pk__in=ids).update(deleted_at=timezone.now())

        rows, _ = _rows(session_client, issue, create_user, feed)

        assert rows
        for row in rows:
            urls = [
                row["actor_detail"]["avatar_url"],
                row["project_detail"]["cover_image_url"],
                row["workspace_detail"]["logo_url"],
            ]
            assert urls == [f"/api/assets/v2/static/{asset_id}/" for asset_id in ids]

    def test_comment_writes_answer_without_the_description(self, session_client, issue):
        base = f"/api/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}/comments/"
        created = session_client.post(base, {"comment_html": "<p>one</p>"}, format="json")
        assert created.status_code == 201, created.data
        updated = session_client.patch(f"{base}{created.data['id']}/", {"comment_html": "<p>two</p>"}, format="json")
        assert updated.status_code == 200, updated.data
        listed = session_client.get(base)

        for row in (created.data, updated.data, listed.data[0]):
            assert set(row["issue_detail"]) == ISSUE_DETAIL_KEYS

    def test_public_comments_leave_out_the_description(self, api_client, workspace, project, issue, create_user):
        board = DeployBoard.objects.create(
            entity_name="project",
            entity_identifier=project.id,
            project=project,
            workspace=workspace,
            is_comments_enabled=True,
        )
        _add_entries(issue, create_user, 1)
        IssueComment.objects.filter(issue=issue).update(access="EXTERNAL")

        response = api_client.get(f"/api/public/anchor/{board.anchor}/issues/{issue.id}/comments/")

        assert response.status_code == 200, response.data
        assert [set(row["issue_detail"]) for row in response.data] == [ISSUE_DETAIL_KEYS]

    @pytest.mark.parametrize("serializer", [IssueActivitySerializer, IssueCommentSerializer])
    def test_only_the_descriptions_left_the_embedded_work_item(self, issue, create_user, serializer):
        """The notification task reads ``issue_detail.id``; the archive keeps the full serializer."""
        _add_entries(issue, create_user, 1)
        row = serializer(serializer.Meta.model.objects.get(issue=issue)).data
        full = dict(IssueFlatSerializer(issue).data)

        assert full.pop("description_html") and full.pop("description_json")
        as_json = [json.loads(json.dumps(item, cls=DjangoJSONEncoder)) for item in (row["issue_detail"], full)]
        assert as_json[0] == as_json[1]
        assert as_json[0]["id"] == str(issue.id)


@pytest.mark.contract
def test_project_covers_are_read_with_the_projects(session_client, workspace, project, create_user):
    def details():
        with CaptureQueriesContext(connection) as queries:
            response = session_client.get(f"/api/workspaces/{workspace.slug}/projects/details/")
        assert response.status_code == 200, response.data
        covers = {row["cover_image_url"] for row in response.data}
        return covers, [query for query in queries.captured_queries if 'FROM "file_assets"' in query["sql"]]

    second = Project.objects.create(name="Second", identifier="SCD", workspace=workspace, created_by=create_user)
    second.cover_image_asset = _asset(FileAsset.EntityTypeContext.PROJECT_COVER, workspace, project=second)
    second.save()
    ProjectMember.objects.create(project=second, member=create_user, workspace=workspace, role=20)

    covers, asset_queries = details()

    assert covers == {f"/api/assets/v2/static/{item.cover_image_asset_id}/" for item in (project, second)}
    assert asset_queries == []
