# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The drafts list refuses the "None" filters of work items instead of answering without drafts."""

import pytest

from plane.db.models import DraftIssue


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftNoneFilter:
    @pytest.fixture
    def url(self, workspace, create_user):
        draft = DraftIssue.objects.create(name="Draft", workspace=workspace)
        DraftIssue.objects.filter(pk=draft.pk).update(created_by=create_user)
        return f"/api/workspaces/{workspace.slug}/draft-issues/"

    @pytest.mark.parametrize("name", ["labels", "assignees", "module", "cycle"])
    @pytest.mark.parametrize("value", ["None", "None,7c9e6679-7425-40de-944b-e07fc1f90ae7"])
    def test_refused(self, session_client, url, name, value):
        response = session_client.get(url, {name: value})

        assert response.status_code == 400
        assert name in response.data["error"]

    def test_other_filters_work(self, session_client, url):
        for params in ({}, {"priority": "none"}, {"parent": "None"}):
            assert [row["name"] for row in session_client.get(url, params).data["results"]] == ["Draft"]
