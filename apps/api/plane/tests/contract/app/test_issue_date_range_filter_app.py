# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A ``created_at__range`` or ``updated_at__range`` filter that is not exactly
two dates is a 400 on every issue list using ``IssueFilterSet``, not a server
error and not a filter silently dropped. A well-formed range still filters, as
"a,b" or as the JSON list ["a", "b"]. The legacy ``created_at`` filter bounds
"N_weeks"/"N_months" and parses its dates, so neither overflows into a 500."""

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

    @pytest.mark.parametrize("field", ["created_at__range", "updated_at__range"])
    @pytest.mark.parametrize(
        "value",
        [
            # No such day.
            "2026-02-30,2026-03-01",
            # A date-time with an offset is not a date.
            "2026-07-28T00:00:00+02:00,2026-07-30",
            "2026-07-28,2026-07-30T23:59:59Z",
            # The JSON list form with the wrong number of dates.
            ["2026-07-28"],
            ["2026-07-28", "2026-07-29", "2026-07-30"],
            # Two items, but one holds a comma: not two bounds.
            ["2026-07-28,2026-07-29", "2026-07-30"],
            ["2026-07-28", "2026-07-29,2026-07-30"],
            [],
        ],
    )
    def test_invalid_dates_and_lists_are_400(self, session_client, workspace, project, field, value):
        url = _urls(workspace, project)[0]
        response = session_client.get(url, {"filters": json.dumps({field: value})})
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_the_json_list_form_of_two_dates_is_a_range(self, session_client, workspace, project):
        url = _urls(workspace, project)[0]
        response = session_client.get(url, {"filters": json.dumps({"created_at__range": ["2000-01-01", "2999-12-31"]})})
        assert response.status_code == status.HTTP_200_OK
        assert [row["name"] for row in response.data["results"]] == ["today"]
        response = session_client.get(url, {"filters": json.dumps({"created_at__range": ["2000-01-01", "2000-01-02"]})})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []

    @pytest.mark.parametrize(
        "value",
        [
            "99999999999_weeks;after;fromnow",
            "99999999999_months;before;ago",
            "1001_weeks;after;fromnow",
            # Past the integer conversion limit: no longer a relative date, and not a date.
            "9" * 5000 + "_weeks;after;fromnow",
            "2026-02-30;after",
            "not-a-date;before",
        ],
    )
    def test_legacy_date_filters_out_of_range_are_400(self, session_client, workspace, project, value):
        url = _urls(workspace, project)[0]
        response = session_client.get(url, {"created_at": value})
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize("value", ["1000_months;after;ago", "2_weeks;before;fromnow", "2026-07-28;after"])
    def test_legacy_date_filters_in_range_still_work(self, session_client, workspace, project, value):
        url = _urls(workspace, project)[0]
        assert session_client.get(url, {"created_at": value}).status_code == status.HTTP_200_OK

    def test_well_formed_range_filters(self, session_client, workspace, project):
        url = _urls(workspace, project)[0]
        response = session_client.get(url, {"filters": json.dumps({"created_at__range": "2000-01-01,2999-12-31"})})
        assert response.status_code == status.HTTP_200_OK
        assert [row["name"] for row in response.data["results"]] == ["today"]
        response = session_client.get(url, {"filters": json.dumps({"created_at__range": "2000-01-01,2000-01-02"})})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []
