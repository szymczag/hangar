# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One notification per person for what happened to a Workshop's checklist tasks.

A checklist creates, and a moved Workshop re-dates, many tasks at once. Each task
keeps its own history entry, but its people hear of all of them together: one
notification, and one entry in one email, on the Workshop the tasks belong to.
"""

from uuid import UUID

from django.db import transaction
from django.utils import timezone

from plane.bgtasks.notification_task import hidden_from
from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueAssignee,
    IssueSubscriber,
    Notification,
    ProjectMember,
    StateGroup,
    UserNotificationPreference,
)

# The `field` of the notification: what happened to the tasks.
TASKS_ASSIGNED = "checklist_tasks_assigned"
DUE_DATES_CHANGED = "checklist_due_dates"
CHECKLIST_FIELDS = (TASKS_ASSIGNED, DUE_DATES_CHANGED)


def _people(field, task_ids, project_id):
    """Who hears about which of the tasks: `{user_id: {task_id, ...}}`.

    New tasks concern the people holding them. A changed due date also concerns
    whoever else follows the task.
    """
    rows = set(
        IssueAssignee.objects.filter(issue_id__in=task_ids, project_id=project_id).values_list(
            "assignee_id", "issue_id"
        )
    )
    if field == DUE_DATES_CHANGED:
        rows.update(
            IssueSubscriber.objects.filter(issue_id__in=task_ids, project_id=project_id).values_list(
                "subscriber_id", "issue_id"
            )
        )
    people = {}
    for user_id, task_id in rows:
        people.setdefault(user_id, set()).add(task_id)
    members = ProjectMember.objects.filter(project_id=project_id, member_id__in=people, is_active=True)
    return {user_id: people[user_id] for user_id in members.values_list("member_id", flat=True)}


def _task_lines(field, tasks):
    """The tasks as the email names them, the earliest due first."""
    undated = ": no due date" if field == DUE_DATES_CHANGED else ""
    return "\n".join(
        f"{task.name}: {task.target_date}" if task.target_date else task.name + undated
        for task in sorted(tasks, key=lambda task: (task.target_date is None, task.target_date, task.name))
    )


def _named_ids(email):
    """The tasks an email names. An email from before they were stored with it names none it can say."""
    return {UUID(task_id) for task_id in email.data.get("task_ids", ())}


@transaction.atomic
def send_checklist_notices(*, field, workshop_id, task_ids, actor_id):
    """Notify each person concerned, except the actor, once. Returns how many were notified."""
    # One notice at a time for a workshop: the second one then finds the email of the first, and both read
    # the dates as they are by then. Moving a workshop takes this lock first too, and none of the others here.
    Issue.objects.select_for_update(no_key=True).filter(pk=workshop_id).values_list("pk").first()
    workshop = Issue.objects.filter(pk=workshop_id).select_related("project", "workspace", "state").first()
    if workshop is None:
        return 0
    tasks = {
        task.id: task
        for task in Issue.objects.filter(pk__in=task_ids, parent_id=workshop.id).only("id", "name", "target_date")
    }
    # As the ordinary notification task does for the person who acted.
    IssueSubscriber.objects.bulk_create(
        [
            IssueSubscriber(
                issue_id=task_id,
                subscriber_id=actor_id,
                project_id=workshop.project_id,
                workspace_id=workshop.workspace_id,
            )
            for task_id in tasks
        ],
        ignore_conflicts=True,
    )
    people = _people(field, list(tasks), workshop.project_id)
    # Emails about this workshop's tasks that are still to be sent would name the old dates.
    waiting = (
        list(
            EmailNotificationLog.objects.select_for_update().filter(
                entity_identifier=workshop.id,
                processed_at__isnull=True,
                data__issue_activity__field__in=CHECKLIST_FIELDS,
            )
        )
        if field == DUE_DATES_CHANGED
        else []
    )
    named = tasks | {
        task.id: task
        for task in Issue.objects.filter(
            pk__in=set().union(*map(_named_ids, waiting)) - set(tasks), parent_id=workshop.id
        )
        .exclude(state__group__in=[StateGroup.COMPLETED.value, StateGroup.CANCELLED.value])
        .only("id", "name", "target_date")
    }
    # The dates of an earlier move, by the person waiting to hear of them: one new email tells both.
    replaced = {}
    for email in waiting:
        if email.data["issue_activity"]["field"] == field:
            replaced.setdefault(email.receiver_id, []).append(email)
    wants_email = dict(
        UserNotificationPreference.objects.filter(user_id__in=people).values_list("user_id", "property_change")
    )
    issue_data = {
        "id": str(workshop.id),
        "name": workshop.name,
        "identifier": workshop.project.identifier,
        "sequence_id": workshop.sequence_id,
        "state_name": workshop.state.name,
        "state_group": workshop.state.group,
    }
    notifications, emails, done = [], [], []
    for user_id, own_ids in people.items():
        if str(user_id) == str(actor_id) or hidden_from(user_id, workshop.project_id, workshop.id):
            continue
        activity = {
            "id": str(workshop.id),
            "verb": "updated",
            "field": field,
            "actor": str(actor_id),
            "new_value": str(len(own_ids)),
            "old_value": "",
            "old_identifier": None,
            "new_identifier": None,
        }
        notifications.append(
            Notification(
                workspace_id=workshop.workspace_id,
                project_id=workshop.project_id,
                sender="in_app:issue_activities:assigned",
                triggered_by_id=actor_id,
                receiver_id=user_id,
                entity_identifier=workshop.id,
                entity_name="issue",
                title=field,
                data={"issue": issue_data, "issue_activity": activity},
            )
        )
        if wants_email.get(user_id):
            earlier = replaced.pop(user_id, [])
            own = [named[task_id] for task_id in own_ids.union(*map(_named_ids, earlier)) if task_id in named]
            done.extend(earlier)
            emails.append(
                EmailNotificationLog(
                    triggered_by_id=actor_id,
                    receiver_id=user_id,
                    entity_identifier=workshop.id,
                    entity_name="issue",
                    data={
                        "task_ids": [str(task.id) for task in own],
                        "issue": {
                            **issue_data,
                            "project_id": str(workshop.project_id),
                            "workspace_slug": workshop.workspace.slug,
                        },
                        "issue_activity": {
                            **activity,
                            "new_value": _task_lines(field, own),
                            "activity_time": timezone.now().isoformat(),
                        },
                    },
                )
            )
    for email in waiting:
        if email in done:
            email.processed_at = timezone.now()
            continue
        if "task_ids" not in email.data:
            continue
        # Its reader gets no new one, as the person who made this move: it goes out with the new dates.
        still = [named[task_id] for task_id in _named_ids(email) if task_id in named]
        email.data["issue_activity"]["new_value"] = _task_lines(email.data["issue_activity"]["field"], still)
        if not still:
            email.processed_at = timezone.now()
    EmailNotificationLog.objects.bulk_update(waiting, ["data", "processed_at"], batch_size=100)
    Notification.objects.bulk_create(notifications, batch_size=100)
    EmailNotificationLog.objects.bulk_create(emails, batch_size=100)
    return len(notifications)
