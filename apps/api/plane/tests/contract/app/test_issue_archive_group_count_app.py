# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The grouped archived work item list counts the archived work items of each group.

The group count filter required ``archived_at`` to be null, so on a list of archived
work items it matched none and every group reported one.
"""

import pytest
from django.utils import timezone
from rest_framework import status

from plane.db.models import Issue, Project, ProjectMember, State


@pytest.fixture
def archived_url(workspace, create_user):
    project = Project.objects.create(name="Archive", identifier="ARC", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    state = State.objects.create(name="Done", project=project, group="completed", default=True)
    for name, priority in (("one", "high"), ("two", "high"), ("three", "high"), ("four", "low")):
        Issue.objects.create(
            name=name,
            workspace=workspace,
            project=project,
            state=state,
            priority=priority,
            archived_at=timezone.now(),
            created_by=create_user,
        )
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/archived-issues/"


@pytest.mark.contract
@pytest.mark.django_db
def test_grouped_archived_list_counts_each_group(session_client, archived_url):
    response = session_client.get(archived_url, {"group_by": "priority"})

    assert response.status_code == status.HTTP_200_OK
    groups = response.data["results"]
    assert groups["high"]["total_results"] == 3
    assert groups["low"]["total_results"] == 1


@pytest.mark.contract
@pytest.mark.django_db
def test_sub_grouped_archived_list_counts_each_group(session_client, archived_url):
    response = session_client.get(archived_url, {"group_by": "priority", "sub_group_by": "state__group"})

    assert response.status_code == status.HTTP_200_OK
    groups = response.data["results"]
    assert groups["high"]["total_results"] == 3
    assert groups["high"]["results"]["completed"]["total_results"] == 3
