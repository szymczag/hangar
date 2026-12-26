# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A slow reader of a page description keeps no database connection."""

import pytest
from django.db import connection

from plane.db.models import Page, Project, ProjectMember, ProjectPage


@pytest.mark.contract
@pytest.mark.django_db(transaction=True)
def test_the_streamed_description_holds_no_connection(session_client, workspace, create_user):
    project = Project.objects.create(name="Docs", identifier="DOC", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20)
    page = Page.objects.create(name="Page", workspace=workspace, owned_by=create_user, description_binary=b"stored")
    ProjectPage.objects.create(project=project, page=page, workspace=workspace)

    response = session_client.get(
        f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/description/"
    )

    assert response.status_code == 200
    assert response.streaming
    assert connection.connection is None
    assert b"".join(response.streaming_content) == b"stored"
