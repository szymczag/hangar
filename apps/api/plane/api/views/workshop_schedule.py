# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A Workshop's sessions through the public API.

The same service as the app's schedule editor writes and removes them, so both
doors validate, refuse collisions, sync to the calendar, move checklist dates and
record the `workshop_schedule` history entry the same way. Reading is open to
every project member the work item is visible to; writing to project admins and
members. A work item that cannot be scheduled here -- capacity planning off,
Workshops not offered in the project, not a Workshop, or hidden from a
restricted guest -- answers 404, like a work item that does not exist.
"""

from django.conf import settings
from django.db import transaction
from drf_spectacular.utils import OpenApiExample, OpenApiRequest, OpenApiResponse
from rest_framework import status
from rest_framework.response import Response

from plane.api.views.base import BaseAPIView
from plane.app.permissions import ProjectEntityPermission
from plane.db.models import Issue, IssueType
from plane.ext.models import CapacityAuditEvent, WorkshopSchedule
from plane.ext.services.issue_types import workshops_enabled
from plane.ext.services.workshop_schedule import (
    WorkshopScheduleError,
    remove_workshop_schedule,
    replace_workshop_schedule,
)
from plane.ext.views.capacity import WorkshopScheduleEndpoint, _audit
from plane.utils.guest_visibility import guest_cannot_view_issue
from plane.utils.openapi import (
    CONFLICT_RESPONSE,
    INVALID_REQUEST_RESPONSE,
    ISSUE_ID_PARAMETER,
    NOT_FOUND_RESPONSE,
)
from plane.utils.openapi.decorators import work_item_docs

NOT_FOUND = {"error": "The requested resource does not exist."}

SESSION_EXAMPLE = {
    "starts_at": "2027-01-12T08:00:00Z",
    "ends_at": "2027-01-12T12:00:00Z",
    "preparation_minutes": 30,
    "travel_before_minutes": 0,
    "travel_after_minutes": 0,
    "trainer_ids": ["2f1c5a7e-3b8d-4e2a-9c61-0d7b4f5e8a13"],
}

SCHEDULE_RESPONSE = OpenApiResponse(
    description="The Workshop's schedule.",
    examples=[
        OpenApiExample(
            name="Workshop schedule",
            value={
                "issue_id": "0b9e6c55-7d2a-4f8e-a1c3-5e6f7a8b9c0d",
                "starts_at": "2027-01-12T08:00:00+00:00",
                "ends_at": "2027-01-12T12:00:00+00:00",
                "preparation_minutes": 30,
                "travel_before_minutes": 0,
                "travel_after_minutes": 0,
                "sessions": [
                    {
                        "id": "7c4d2e1f-0a9b-4c8d-b7e6-f5a4b3c2d1e0",
                        **SESSION_EXAMPLE,
                        "starts_at": "2027-01-12T08:00:00+00:00",
                        "ends_at": "2027-01-12T12:00:00+00:00",
                        "calendar_sync": [],
                    }
                ],
            },
        )
    ],
)


class WorkItemWorkshopScheduleAPIEndpoint(BaseAPIView):
    permission_classes = [ProjectEntityPermission]

    def _workshop(self, request, slug, project_id, issue_id):
        """The Workshop this request may address, or None to answer 404."""
        if not settings.GOOGLE_CALENDAR_CAPACITY_ENABLED:
            return None
        issue = (
            Issue.objects.filter(workspace__slug=slug, project_id=project_id, pk=issue_id)
            .select_related("type", "project")
            .first()
        )
        if (
            issue is None
            or issue.type is None
            or issue.type.system_key != IssueType.SystemKey.WORKSHOP
            or not workshops_enabled(issue.project)
            or guest_cannot_view_issue(request.user.id, issue, workspace__slug=slug)
        ):
            return None
        return issue

    @work_item_docs(
        operation_id="retrieve_work_item_workshop_schedule",
        summary="Retrieve a Workshop's schedule",
        description=(
            "The sessions of a Workshop work item. Available when capacity planning is enabled and the "
            "project offers Workshops."
        ),
        parameters=[ISSUE_ID_PARAMETER],
        responses={200: SCHEDULE_RESPONSE, 404: NOT_FOUND_RESPONSE},
    )
    def get(self, request, slug, project_id, issue_id):
        issue = self._workshop(request, slug, project_id, issue_id)
        schedule = WorkshopSchedule.objects.filter(issue=issue).first() if issue else None
        if schedule is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        return Response(WorkshopScheduleEndpoint._payload(schedule))

    @work_item_docs(
        operation_id="replace_work_item_workshop_schedule",
        summary="Replace a Workshop's schedule",
        description=(
            "Make the Workshop's sessions exactly those sent. A session with an `id` updates that session, one "
            "without is new, and sessions not named are removed. A session without `trainer_ids` gets the "
            "Workshop's trainers. Sending the same sessions again changes nothing. The answer to this request also "
            "has `checklist_dates`: how many checklist tasks got another due date (`changed`), and how many of "
            "those are due today because their own day has passed (`due_today`)."
        ),
        parameters=[ISSUE_ID_PARAMETER],
        request=OpenApiRequest(
            request={"type": "object"},
            examples=[OpenApiExample("One session", value={"sessions": [SESSION_EXAMPLE]})],
        ),
        responses={
            200: SCHEDULE_RESPONSE,
            400: INVALID_REQUEST_RESPONSE,
            404: NOT_FOUND_RESPONSE,
            409: CONFLICT_RESPONSE,
        },
    )
    @transaction.atomic
    def put(self, request, slug, project_id, issue_id):
        issue = self._workshop(request, slug, project_id, issue_id)
        if issue is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        try:
            schedule, checklist_dates = replace_workshop_schedule(
                issue=issue, data=request.data, actor=request.user, request=request
            )
        except WorkshopScheduleError as exc:
            return Response(exc.as_response_body(), status=exc.status_code)
        _audit(
            request,
            workspace_id=issue.workspace_id,
            issue_id=issue.id,
            action=CapacityAuditEvent.Action.WORKSHOP_UPDATED,
            metadata={"session_count": schedule.sessions.count()},
        )
        return Response({**WorkshopScheduleEndpoint._payload(schedule), "checklist_dates": checklist_dates})

    @work_item_docs(
        operation_id="delete_work_item_workshop_schedule",
        summary="Remove a Workshop's schedule",
        description=(
            "Remove all of the Workshop's sessions, withdraw their calendar invitations and clear the due dates "
            "they gave to unfinished checklist tasks."
        ),
        parameters=[ISSUE_ID_PARAMETER],
        responses={204: None, 404: NOT_FOUND_RESPONSE},
    )
    @transaction.atomic
    def delete(self, request, slug, project_id, issue_id):
        issue = self._workshop(request, slug, project_id, issue_id)
        if issue is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        remove_workshop_schedule(issue=issue, actor=request.user, request=request)
        _audit(
            request,
            workspace_id=issue.workspace_id,
            issue_id=issue.id,
            action=CapacityAuditEvent.Action.WORKSHOP_REMOVED,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
