# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The people of a Workshop's checklist hear of their tasks, once per event."""

from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock
from uuid import uuid4

import pytest
from django.db import connection
from django.template.loader import render_to_string
from django.test.utils import CaptureQueriesContext
from freezegun import freeze_time
from rest_framework.test import APIClient

from plane.bgtasks.email_notification_task import create_payload
from plane.bgtasks.issue_activities_task import issue_activity
from plane.bgtasks.issue_description_version_task import issue_description_version_task
from plane.bgtasks.notification_task import notifications
from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueActivity,
    IssueAssignee,
    IssueDescriptionVersion,
    IssueSubscriber,
    Notification,
    Project,
    ProjectMember,
    State,
    User,
    UserNotificationPreference,
    WorkspaceMember,
)
from plane.ext.models import (
    TrainerProfile,
    WorkshopChecklistItem,
    WorkshopChecklistTemplate,
    WorkshopRole,
    WorkshopRoleMember,
)
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type
from plane.ext.services.workshop_checklist import apply_checklist_template, apply_default_checklist
from plane.ext.tasks import notify_checklist_people
from plane.utils.email import generate_plain_text_from_html

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

FIRST = datetime(2027, 1, 12, 8, 0, tzinfo=dt_timezone.utc)


@pytest.fixture(autouse=True)
def clock():
    """Before every date these tests use: a due date that has passed would become today."""
    # Loaded before the clock stops: some client libraries subclass datetime when imported.
    import plane.urls  # noqa: F401

    with freeze_time("2026-12-01T10:00:00Z", tick=True):
        yield


@pytest.fixture(autouse=True)
def enabled(settings):
    settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True


@pytest.fixture
def committed(django_capture_on_commit_callbacks):
    """Call something, then run in-process the background tasks its commit queues; returns the webhook mock."""

    def run(call, *args, **kwargs):
        with (
            mock.patch.object(issue_activity, "delay", side_effect=issue_activity),
            mock.patch.object(issue_description_version_task, "delay", side_effect=issue_description_version_task),
            mock.patch.object(notifications, "delay", side_effect=notifications),
            mock.patch.object(notify_checklist_people, "delay", side_effect=notify_checklist_people),
            mock.patch("plane.bgtasks.webhook_task.model_activity.delay") as webhook,
            django_capture_on_commit_callbacks(execute=True),
        ):
            result = call(*args, **kwargs)
        return result, webhook

    return run


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="Training", identifier="TRN", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    State.objects.create(name="Backlog", project=project, workspace=workspace, group="backlog", default=True)
    ensure_project_system_types(project)
    ensure_project_workshop_type(project)
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    return project


@pytest.fixture
def person(workspace):
    def make(project=None, role=15):
        project = project or Project.objects.get(workspace=workspace)
        uid = uuid4().hex[:8]
        user = User.objects.create(email=f"{uid}@hangar.test", username=uid, display_name=uid)
        WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
        ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role)
        UserNotificationPreference.objects.get_or_create(user=user)
        return user

    return make


@pytest.fixture
def workshop(project, create_user):
    issue = Issue.objects.create(
        name="NetSec workshop",
        project=project,
        workspace=project.workspace,
        type=ensure_project_workshop_type(project),
        created_by=create_user,
    )
    IssueAssignee.objects.create(issue=issue, assignee=create_user, project=project, workspace=project.workspace)
    return issue


def _template(workspace, *items):
    """A default template of `(title, offset_days, holder or role)` items."""
    template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name="Standard", is_default=True)
    for position, (title, offset, holder) in enumerate(items):
        assignment = {}
        if isinstance(holder, WorkshopRole):
            assignment = {"assignee_mode": WorkshopChecklistItem.AssigneeMode.ROLE, "role": holder}
        elif holder is not None:
            assignment = {"assignee_mode": WorkshopChecklistItem.AssigneeMode.FIXED, "assignee": holder}
        WorkshopChecklistItem.objects.create(
            template=template, position=position, title=title, offset_days=offset, **assignment
        )
    return template


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _schedule(user, issue, starts_at, trainer):
    response = _client(user).put(
        f"/api/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/work-items/{issue.id}/workshop-schedule/",
        {
            "sessions": [
                {
                    "starts_at": starts_at.isoformat(),
                    "ends_at": (starts_at + timedelta(hours=4)).isoformat(),
                    "trainer_ids": [str(trainer.id)],
                }
            ]
        },
        format="json",
    )
    assert response.status_code == 200, response.data
    return response


def _task(workshop, name, holder):
    task = Issue.objects.create(name=name, project=workshop.project, workspace=workshop.workspace, parent=workshop)
    IssueAssignee.objects.create(issue=task, assignee=holder, project=workshop.project, workspace=workshop.workspace)
    return task


def _received(user):
    """The person's notifications, oldest first, as (work item, field, number of tasks)."""
    return [
        (row.entity_identifier, row.data["issue_activity"]["field"], row.data["issue_activity"]["new_value"])
        for row in Notification.objects.filter(receiver=user).order_by("created_at")
    ]


class TestNewTasks:
    def test_each_task_does_what_a_task_made_by_hand_does(self, committed, workspace, workshop, person, create_user):
        holder = person()
        template = _template(workspace, ("Prepare", -7, holder), ("Publish", -1, None))

        result, webhook = committed(apply_checklist_template, template=template, issue=workshop, actor=create_user)

        prepare, publish = result["created"]
        assert IssueActivity.objects.filter(issue=prepare, field="assignees", new_identifier=holder.id).count() == 1
        assert IssueActivity.objects.filter(issue=publish, field="assignees").count() == 0
        for task in (prepare, publish):
            assert IssueActivity.objects.filter(issue=task, verb="created", field=None).count() == 1
            assert IssueDescriptionVersion.objects.filter(issue=task).count() == 1
        assert {call.kwargs["model_id"] for call in webhook.call_args_list} == {str(prepare.id), str(publish.id)}
        assert all(call.kwargs["slug"] == workspace.slug for call in webhook.call_args_list)
        assert IssueSubscriber.objects.filter(issue=prepare, subscriber=holder).exists()
        assert IssueSubscriber.objects.filter(issue=prepare, subscriber=create_user).exists()

    def test_a_person_with_several_tasks_is_notified_once(self, committed, workspace, workshop, person, create_user):
        busy, other, idle = person(), person(), person()
        role = WorkshopRole.objects.create(workspace=workspace, name="Streaming")
        for member in (busy, other):
            WorkshopRoleMember.objects.create(role=role, member=member)
        template = _template(workspace, ("Prepare", -7, busy), ("Stream", 0, role), ("Mine", 1, create_user))

        committed(apply_checklist_template, template=template, issue=workshop, actor=create_user)

        assert _received(busy) == [(workshop.id, "checklist_tasks_assigned", "2")]
        assert _received(other) == [(workshop.id, "checklist_tasks_assigned", "1")]
        assert _received(idle) == _received(create_user) == []

        inbox = _client(busy).get(f"/api/workspaces/{workspace.slug}/users/notifications/")
        assert [row["data"]["issue"]["name"] for row in inbox.data] == ["NetSec workshop"]
        assigned = _client(busy).get(f"/api/workspaces/{workspace.slug}/users/notifications/?type=assigned")
        assert [row["id"] for row in assigned.data] == [row["id"] for row in inbox.data]

    def test_the_email_names_the_tasks_and_follows_the_preference(
        self, committed, workspace, workshop, person, create_user
    ):
        reader, silent = person(), person()
        UserNotificationPreference.objects.filter(user=silent).update(property_change=False)
        template = _template(workspace, ("Prepare <b>", -7, reader), ("Publish", -1, reader), ("Collect", 1, silent))

        committed(apply_checklist_template, template=template, issue=workshop, actor=create_user)

        assert len(_received(silent)) == 1
        email = EmailNotificationLog.objects.get()
        assert (email.receiver_id, email.entity_identifier) == (reader.id, workshop.id)
        changes = create_payload({str(create_user.id): [email.data]})[str(create_user.id)]
        html = render_to_string(
            "emails/notifications/issue-updates.html", {"data": [{"changes": changes}], "actors_involved": 1}
        )
        assert "Tasks assigned to you:" in html
        assert "Prepare &lt;b&gt;" in html
        text = [line.strip() for line in generate_plain_text_from_html(html).splitlines()]
        assert text[text.index("Prepare <b>") + 1] == "Publish"

    def test_nothing_is_queued_when_the_checklist_is_rolled_back(
        self, committed, workspace, workshop, person, create_user
    ):
        _template(workspace, ("Prepare", -7, person()))
        with (
            mock.patch("plane.ext.services.workshop_checklist.set_manual_order", side_effect=RuntimeError),
            mock.patch.object(notify_checklist_people, "delay") as notify,
        ):
            result, webhook = committed(apply_default_checklist, workshop, actor=create_user)

        assert result == {"created": [], "skipped_assignees": [], "due_today": 0, "failed": True}
        assert Issue.objects.filter(parent=workshop).count() == 0
        webhook.assert_not_called()
        notify.assert_not_called()

    def test_the_people_are_told_only_after_the_commit(
        self, workspace, workshop, person, create_user, django_capture_on_commit_callbacks
    ):
        template = _template(workspace, ("Prepare", -7, person()))
        with (
            mock.patch.object(notify_checklist_people, "delay") as notify,
            mock.patch.object(issue_activity, "delay") as activity,
            mock.patch.object(issue_description_version_task, "delay"),
            mock.patch("plane.bgtasks.webhook_task.model_activity.delay"),
        ):
            with django_capture_on_commit_callbacks() as callbacks:
                apply_checklist_template(template=template, issue=workshop, actor=create_user)
            assert callbacks
            notify.assert_not_called()
            activity.assert_not_called()

            for callback in callbacks:
                callback()
            notify.assert_called_once()
            activity.assert_called_once()

    def test_a_follower_of_a_task_hears_nothing_of_a_new_assignment(self, workspace, workshop, person, create_user):
        holder, follower = person(), person()
        task = _task(workshop, "Prepare", holder)
        IssueSubscriber.objects.create(
            issue=task, subscriber=follower, project=workshop.project, workspace=workshop.workspace
        )

        notify_checklist_people("checklist_tasks_assigned", str(workshop.id), [str(task.id)], str(create_user.id))

        assert _received(holder) == [(workshop.id, "checklist_tasks_assigned", "1")]
        assert _received(follower) == []

    def test_a_guest_who_cannot_see_the_workshop_hears_nothing(self, workspace, workshop, person, create_user):
        guest = person(role=5)
        task = _task(workshop, "Prepare", guest)

        def notify():
            notify_checklist_people("checklist_tasks_assigned", str(workshop.id), [str(task.id)], str(create_user.id))

        notify()
        assert _received(guest) == []
        assert not EmailNotificationLog.objects.exists()

        Project.objects.filter(pk=workshop.project_id).update(guest_view_all_features=True)
        notify()
        assert len(_received(guest)) == 1

    def test_a_task_moved_elsewhere_meanwhile_is_not_counted(self, workspace, workshop, person, create_user):
        holder = person()
        here, gone = _task(workshop, "Prepare", holder), _task(workshop, "Publish", holder)
        Issue.objects.filter(pk=gone.pk).update(parent=None)

        notify_checklist_people(
            "checklist_tasks_assigned", str(workshop.id), [str(here.id), str(gone.id)], str(create_user.id)
        )

        assert _received(holder) == [(workshop.id, "checklist_tasks_assigned", "1")]

    @pytest.mark.parametrize("route", ["app", "public API", "type change", "apply endpoint"])
    def test_every_route_notifies(
        self, route, committed, workspace, workshop, project, person, create_user, api_key_client
    ):
        holder = person()
        _template(workspace, ("Prepare", -7, holder), ("Publish", -1, holder))
        workshop_type = str(workshop.type_id)
        client = _client(create_user)
        base = f"/api/workspaces/{workspace.slug}/projects/{project.id}"
        assignees = [str(create_user.id)]
        if route == "app":
            payload = {"name": "New", "type_id": workshop_type, "assignee_ids": assignees}
            response, _ = committed(client.post, f"{base}/issues/", payload, format="json")
        elif route == "public API":
            payload = {"name": "New", "type_id": workshop_type, "assignees": assignees}
            response, _ = committed(
                api_key_client.post,
                f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/work-items/",
                payload,
                format="json",
            )
        elif route == "type change":
            task = Issue.objects.create(
                name="Task", project=project, workspace=workspace, type=ensure_project_system_types(project)[0]
            )
            payload = {"type_id": workshop_type, "assignee_ids": assignees}
            response, _ = committed(client.patch, f"{base}/issues/{task.id}/", payload, format="json")
        else:
            response, _ = committed(client.post, f"{base}/work-items/{workshop.id}/apply-checklist/", {}, format="json")

        assert response.status_code in (200, 201, 204), response.data
        assert [row[1:] for row in _received(holder)] == [("checklist_tasks_assigned", "2")]

    def test_a_calendar_import_notifies(self, committed, settings, workspace, project, person, create_user):
        from cryptography.fernet import Fernet

        from plane.ext.services.training_import import import_training
        from plane.tests.contract.app.test_training_import_app import _occurrence, _rule

        settings.CALENDAR_TOKEN_ENCRYPTION_KEYS = (Fernet.generate_key().decode(),)
        TrainerProfile.objects.all().delete()
        holder = person()
        _template(workspace, ("Prepare", -7, holder), ("Publish", -1, holder))
        occurrence = _occurrence(workspace, create_user, _rule(workspace))

        (issue, error, *_), _ = committed(
            import_training, occurrence.event_key, workspace_id=workspace.id, project=project, actor=create_user
        )

        assert error is None
        assert _received(holder) == [(issue.id, "checklist_tasks_assigned", "2")]

    def test_accepting_an_intake_workshop_notifies(self, committed, workspace, person, create_user):
        from plane.tests.contract.app.test_workshop_rules_history_app import (
            _intake_project,
            _intake_url,
            _submit_workshop_to_intake,
        )

        project, guest = _intake_project(workspace, create_user)
        TrainerProfile.objects.create(workspace=workspace, user=create_user)
        holder = person(project)
        _template(workspace, ("Prepare", -7, holder), ("Publish", -1, holder))
        issue = _submit_workshop_to_intake(project, guest, assignee_ids=[str(create_user.id)])

        response, _ = committed(_client(create_user).patch, _intake_url(project, issue), {"status": 1}, format="json")

        assert response.status_code == 200, response.data
        assert _received(holder) == [(issue.id, "checklist_tasks_assigned", "2")]

    def test_the_queries_for_one_more_task_stay_constant(self, workspace, workshop, person, create_user):
        def queries(count):
            WorkshopChecklistTemplate.objects.all().delete()
            holder = person()
            template = _template(workspace, *[(f"{count}-{n}", -n, holder) for n in range(count)])
            with (
                mock.patch("plane.db.mixins.soft_delete_related_objects"),
                CaptureQueriesContext(connection) as made,
            ):
                apply_checklist_template(template=template, issue=workshop, actor=create_user)
            return len(made)

        queries(1)
        two, four, eight = queries(2), queries(4), queries(8)
        assert eight - four == 2 * (four - two)

    def test_the_notification_task_does_not_query_per_task(self, workspace, workshop, person, create_user):
        holder = person()

        def queries(count):
            tasks = [
                Issue.objects.create(
                    name=f"{count}-{n}", project=workshop.project, workspace=workspace, parent=workshop
                )
                for n in range(count)
            ]
            for task in tasks:
                IssueAssignee.objects.create(issue=task, assignee=holder, project=workshop.project, workspace=workspace)
            with CaptureQueriesContext(connection) as made:
                notify_checklist_people(
                    "checklist_due_dates", str(workshop.id), [str(task.id) for task in tasks], str(create_user.id)
                )
            return len(made)

        queries(1)  # from here on there is an unsent email to replace
        assert queries(2) == queries(10)


class TestOrder:
    def test_lists_show_the_checklist_in_its_order(self, committed, workspace, workshop, project, create_user):
        titles = ["Prepare", "Publish", "Deliver", "Collect"]
        template = _template(workspace, *[(title, 0, None) for title in titles])

        result, _ = committed(apply_checklist_template, template=template, issue=workshop, actor=create_user)

        assert [task.name for task in result["created"]] == titles
        response = _client(create_user).get(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{workshop.id}/sub-issues/"
        )
        assert [task["name"] for task in response.data["sub_issues"]] == titles
        manual = Issue.objects.filter(parent=workshop).order_by("sort_order").values_list("name", flat=True)
        assert list(manual) == titles

    def test_a_copy_of_the_workshop_keeps_both_orders(self, committed, workspace, workshop, project, create_user):
        titles = ["Prepare", "Publish", "Collect"]
        template = _template(workspace, *[(title, 0, None) for title in titles])
        committed(apply_checklist_template, template=template, issue=workshop, actor=create_user)

        response, _ = committed(
            _client(create_user).post,
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/",
            {"name": "Copy", "copy_sub_items_from": str(workshop.id)},
            format="json",
        )

        assert response.status_code == 201, response.data
        copies = Issue.objects.filter(parent_id=response.data["id"])
        assert list(copies.order_by("-created_at").values_list("name", flat=True)) == titles
        assert list(copies.order_by("sort_order").values_list("name", flat=True)) == titles


class TestMoving:
    @pytest.fixture
    def scheduled(self, committed, workspace, workshop, person, create_user):
        """A Workshop on FIRST whose checklist has two tasks for one person and one for another."""
        first, second = person(), person()
        template = _template(workspace, ("Prepare", -7, first), ("Publish", -1, first), ("Collect", 1, second))
        committed(apply_checklist_template, template=template, issue=workshop, actor=create_user)
        committed(_schedule, create_user, workshop, FIRST, create_user)
        Notification.objects.all().delete()
        EmailNotificationLog.objects.all().delete()
        return first, second

    def test_scheduling_and_moving_send_each_holder_one_notification(self, committed, workshop, scheduled, create_user):
        first, second = scheduled

        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)

        assert _received(first) == [(workshop.id, "checklist_due_dates", "2")]
        assert _received(second) == [(workshop.id, "checklist_due_dates", "1")]
        assert _received(create_user) == []
        email = EmailNotificationLog.objects.get(receiver=first)
        assert email.data["issue_activity"]["new_value"] == "Prepare: 2027-01-12\nPublish: 2027-01-18"
        prepare = Issue.objects.get(parent=workshop, name="Prepare")
        assert IssueActivity.objects.filter(issue=prepare, field="target_date").count() == 2

    def test_a_second_move_replaces_the_email_that_has_not_been_sent(self, committed, workshop, scheduled, create_user):
        first, _ = scheduled

        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)
        committed(_schedule, create_user, workshop, FIRST + timedelta(days=8), create_user)

        assert len(_received(first)) == 2
        waiting = EmailNotificationLog.objects.get(receiver=first, processed_at__isnull=True)
        assert waiting.data["issue_activity"]["new_value"] == "Prepare: 2027-01-13\nPublish: 2027-01-19"

    def test_a_second_move_leaves_other_waiting_emails_alone(self, committed, workshop, scheduled, create_user):
        first, second = scheduled
        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)
        kept = EmailNotificationLog.objects.get(receiver=second)
        comment = EmailNotificationLog.objects.get(receiver=first)
        comment.pk = None
        comment.data = {"issue_activity": {"field": "comment", "new_value": "Hello"}}
        comment.save()
        # Only the first person's tasks move now.
        prepare = Issue.objects.get(parent=workshop, name="Prepare")
        notify_checklist_people("checklist_due_dates", str(workshop.id), [str(prepare.id)], str(create_user.id))

        kept.refresh_from_db()
        comment.refresh_from_db()
        assert kept.processed_at is None and kept.data["issue_activity"]["new_value"] == "Collect: 2027-01-20"
        assert comment.processed_at is None and comment.data["issue_activity"]["new_value"] == "Hello"

    def test_a_move_is_announced_only_after_the_commit(
        self, workshop, scheduled, create_user, django_capture_on_commit_callbacks
    ):
        with (
            mock.patch.object(notify_checklist_people, "delay") as notify,
            mock.patch.object(issue_activity, "delay") as activity,
        ):
            with django_capture_on_commit_callbacks() as callbacks:
                _schedule(create_user, workshop, FIRST + timedelta(days=7), create_user)
            notify.assert_not_called()
            activity.assert_not_called()

            for callback in callbacks:
                callback()
        notify.assert_called_once()
        assert activity.call_count >= 3

    def test_the_waiting_email_of_another_workshop_stays(self, committed, workshop, scheduled, create_user):
        first, _ = scheduled
        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)
        email = EmailNotificationLog.objects.get(receiver=first)
        EmailNotificationLog.objects.filter(pk=email.pk).update(entity_identifier=uuid4())

        committed(_schedule, create_user, workshop, FIRST + timedelta(days=8), create_user)

        other = EmailNotificationLog.objects.get(pk=email.pk)
        assert other.processed_at is None and other.data == email.data

    def test_a_waiting_email_without_task_ids_is_replaced_or_left_as_it_is(
        self, committed, workshop, scheduled, create_user
    ):
        first, second = scheduled
        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)
        for email in EmailNotificationLog.objects.all():
            del email.data["task_ids"]
            email.save()
        prepare = Issue.objects.get(parent=workshop, name="Prepare")

        notify_checklist_people("checklist_due_dates", str(workshop.id), [str(prepare.id)], str(create_user.id))

        waiting = EmailNotificationLog.objects.filter(processed_at__isnull=True)
        assert {email.receiver_id: email.data["issue_activity"]["new_value"] for email in waiting} == {
            first.id: "Prepare: 2027-01-12",
            second.id: "Collect: 2027-01-20",
        }

    def test_an_email_with_no_tasks_left_is_not_sent(
        self, committed, workspace, workshop, project, scheduled, create_user
    ):
        first, second = scheduled
        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)
        done = State.objects.create(name="Done", project=project, workspace=workspace, group="completed")
        Issue.objects.filter(parent=workshop, name="Collect").update(state=done)

        committed(_schedule, create_user, workshop, FIRST + timedelta(days=8), create_user)

        assert not EmailNotificationLog.objects.filter(receiver=second, processed_at__isnull=True).exists()
        assert EmailNotificationLog.objects.filter(receiver=first, processed_at__isnull=True).count() == 1

    def test_a_holder_who_moves_the_workshop_again_reads_the_new_dates(
        self, committed, workspace, workshop, project, scheduled, create_user
    ):
        first, second = scheduled
        TrainerProfile.objects.create(workspace=workspace, user=first)
        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)

        committed(_schedule, first, workshop, FIRST + timedelta(days=8), create_user)

        waiting = EmailNotificationLog.objects.get(receiver=first, processed_at__isnull=True)
        assert waiting.data["issue_activity"]["new_value"] == "Prepare: 2027-01-13\nPublish: 2027-01-19"
        assert len(_received(first)) == 1
        assert len(_received(second)) == 2

    def test_an_email_about_new_tasks_goes_out_with_the_dates_of_a_later_move(
        self, committed, workspace, workshop, person, create_user
    ):
        holder = person()
        template = _template(workspace, ("Prepare", -7, holder))
        committed(_schedule, create_user, workshop, FIRST, create_user)
        committed(apply_checklist_template, template=template, issue=workshop, actor=create_user)

        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)

        waiting = EmailNotificationLog.objects.filter(receiver=holder, processed_at__isnull=True)
        assert sorted(
            (email.data["issue_activity"]["field"], email.data["issue_activity"]["new_value"]) for email in waiting
        ) == [
            ("checklist_due_dates", "Prepare: 2027-01-12"),
            ("checklist_tasks_assigned", "Prepare: 2027-01-12"),
        ]

    def test_the_email_lists_the_earliest_task_first(self, workspace, workshop, person, create_user):
        holder = person()
        tasks = [_task(workshop, name, holder) for name in ("Undated", "Late", "Early B", "Early A")]
        for task, date in zip(tasks[1:], ("2027-02-01", "2027-01-05", "2027-01-05"), strict=True):
            Issue.objects.filter(pk=task.pk).update(target_date=date)

        notify_checklist_people(
            "checklist_due_dates", str(workshop.id), [str(task.id) for task in tasks], str(create_user.id)
        )

        changes = create_payload({str(create_user.id): [EmailNotificationLog.objects.get().data]})
        html = render_to_string(
            "emails/notifications/issue-updates.html",
            {"data": [{"changes": changes[str(create_user.id)]}], "actors_involved": 1},
        )
        text = [line.strip() for line in generate_plain_text_from_html(html).splitlines() if line.strip()]
        start = text.index("New due dates:") + 1
        assert text[start : start + 4] == [
            "Early A: 2027-01-05",
            "Early B: 2027-01-05",
            "Late: 2027-02-01",
            "Undated: no due date",
        ]

    @pytest.mark.parametrize("group", ["completed", "cancelled"])
    def test_unchanged_and_finished_tasks_and_the_mover_send_nothing(
        self, group, committed, workspace, workshop, project, scheduled, create_user
    ):
        first, second = scheduled
        done = State.objects.create(name="Done", project=project, workspace=workspace, group=group)
        Issue.objects.filter(parent=workshop, name="Collect").update(state=done)
        TrainerProfile.objects.create(workspace=workspace, user=first)
        ProjectMember.objects.filter(project=project, member=first).update(role=20)

        committed(_schedule, create_user, workshop, FIRST + timedelta(hours=2), create_user)
        assert Notification.objects.filter(data__issue_activity__field="checklist_due_dates").count() == 0

        committed(_schedule, first, workshop, FIRST + timedelta(days=1), create_user)
        moved = Notification.objects.filter(data__issue_activity__field="checklist_due_dates")
        assert {row.receiver_id for row in moved} == {create_user.id}

    def test_a_follower_of_a_task_hears_of_its_new_date(self, committed, workshop, scheduled, person, create_user):
        follower = person()
        prepare = Issue.objects.get(parent=workshop, name="Prepare")
        IssueSubscriber.objects.create(
            issue=prepare, subscriber=follower, project=workshop.project, workspace=workshop.workspace
        )

        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)

        assert _received(follower) == [(workshop.id, "checklist_due_dates", "1")]

    def test_a_person_who_left_the_project_hears_nothing(self, committed, workshop, project, scheduled, create_user):
        first, _ = scheduled
        ProjectMember.objects.filter(project=project, member=first).update(is_active=False)

        committed(_schedule, create_user, workshop, FIRST + timedelta(days=7), create_user)

        assert _received(first) == []
