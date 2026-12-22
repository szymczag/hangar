# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from plane.api.views.workshop_schedule import WorkItemWorkshopScheduleAPIEndpoint

urlpatterns = [
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:issue_id>/workshop-schedule/",
        WorkItemWorkshopScheduleAPIEndpoint.as_view(http_method_names=["get", "put", "delete"]),
        name="work-item-workshop-schedule",
    ),
    # The deprecated `issues` prefix, as for every other work item route.
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/issues/<uuid:issue_id>/workshop-schedule/",
        WorkItemWorkshopScheduleAPIEndpoint.as_view(http_method_names=["get", "put", "delete"]),
        name="workshop-schedule",
    ),
]
