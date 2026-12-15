# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A ``created_at__range`` or ``updated_at__range`` filter that is not exactly
two dates is a 400 on every issue list using ``IssueFilterSet``, not a server
error and not a filter silently dropped. A well-formed range still filters."""

import json

import pytest
from rest_framework import status

from plane.db.models import Issue, Project, ProjectMember, State


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Ranges", identifier="RNG", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    State.objects.create(
        name="Todo", group="unstarted", color="#ff0000", project=project, workspace=workspace, default=True
    )
    Issue.objects.create(name="today", project=project, workspace=workspace, created_by=create_user)
    return project


def _urls(workspace, project):
    base = f"/api/workspaces/{workspace.slug}"
    return [
        f"{base}/projects/{project.id}/issues/",
        f"{base}/projects/{project.id}/archived-issues/",
        f"{base}/issues/",
    ]


@pytest.mark.contract
@pytest.mark.django_db
class TestDateRangeFilter:
    @pytest.mark.parametrize("field", ["created_at__range", "updated_at__range"])
    @pytest.mark.parametrize(
        "value",
        ["2026-07-30", "2026-07-28,2026-07-29,2026-07-30", "", "2026-07-28,"],
    )
    def test_malformed_range_is_400(self, session_client, workspace, project, field, value):
        for url in _urls(workspace, project):
            response = session_client.get(url, {"filters": json.dumps({field: value})})
            assert response.status_code == status.HTTP_400_BAD_REQUEST, url

    def test_well_formed_range_filters(self, session_client, workspace, project):
        url = _urls(workspace, project)[0]
        response = session_client.get(url, {"filters": json.dumps({"created_at__range": "2000-01-01,2999-12-31"})})
        assert response.status_code == status.HTTP_200_OK
        assert [row["name"] for row in response.data["results"]] == ["today"]
        response = session_client.get(url, {"filters": json.dumps({"created_at__range": "2000-01-01,2000-01-02"})})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []
