# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""An edit of a work item publishes its description only when the edit changes it (#712).

The tasks an edit queues run here in order, each from the message as the broker
would deliver it.
"""

import json
from unittest import mock

import pytest
from celery.app.task import Task
from kombu.utils.json import dumps, loads

from plane.app.serializers import IssueActivitySerializer
from plane.bgtasks.email_notification_task import send_email_notification
from plane.bgtasks.issue_activities_task import NotificationActivitySerializer
from plane.db.models import (
    DeployBoard,
    DraftIssue,
    EmailNotificationLog,
    Intake,
    IntakeIssue,
    Issue,
    IssueActivity,
    IssueDescriptionVersion,
    IssueMention,
    IssueSubscriber,
    IssueType,
    Label,
    Notification,
    Project,
    ProjectMember,
    State,
    User,
    UserNotificationPreference,
    Webhook,
    WorkspaceMember,
)
from plane.ext.services.issue_types import ensure_project_system_types

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

EDIT_TASKS = {
    "issue_activity",
    "notifications",
    "model_activity",
    "webhook_activity",
    "issue_description_version_task",
}
LONG_TEXT = "<p>" + "lorem ipsum dolor sit amet " * 3800 + "</p>"


def mention(user):
    return f'<mention-component entity_name="user_mention" entity_identifier="{user.id}"></mention-component>'


@pytest.fixture(autouse=True)
def raise_task_errors():
    # The tasks log and swallow errors; "nothing was stored" must not pass on a crash.
    def reraise(error, *args, **kwargs):
        raise error

    modules = ("issue_activities_task", "notification_task", "webhook_task", "issue_description_version_task")
    with (
        mock.patch(f"plane.bgtasks.{modules[0]}.log_exception", side_effect=reraise),
        mock.patch(f"plane.bgtasks.{modules[1]}.log_exception", side_effect=reraise),
        mock.patch(f"plane.bgtasks.{modules[2]}.log_exception", side_effect=reraise),
        mock.patch(f"plane.bgtasks.{modules[3]}.log_exception", side_effect=reraise),
    ):
        yield


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Tasks", identifier="TSK", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    State.objects.create(name="Todo", group="unstarted", project=project, workspace=workspace, default=True)
    ensure_project_system_types(project)
    return project


@pytest.fixture
def member(project):
    user = User.objects.create(email="mentioned@example.com", username="mentioned", display_name="mentioned")
    WorkspaceMember.objects.create(workspace=project.workspace, member=user, role=15)
    ProjectMember.objects.create(project=project, member=user, workspace=project.workspace, role=15)
    return user


@pytest.fixture
def second_member(project):
    user = User.objects.create(email="second@example.com", username="second", display_name="second")
    WorkspaceMember.objects.create(workspace=project.workspace, member=user, role=15)
    ProjectMember.objects.create(project=project, member=user, workspace=project.workspace, role=15)
    return user


@pytest.fixture
def issue(project, member, create_user):
    """A work item with a long description that mentions a member, and that mention on record."""
    issue = Issue(
        name="Item", project=project, workspace=project.workspace, description_html=LONG_TEXT + mention(member)
    )
    issue.save(created_by_id=create_user.id)
    IssueMention.objects.create(issue=issue, mention=member, project=project, workspace=project.workspace)
    IssueSubscriber.objects.create(issue=issue, subscriber=member, project=project, workspace=project.workspace)
    return issue


@pytest.fixture
def webhook(workspace, create_user):
    return Webhook.objects.create(workspace=workspace, url="https://example.com/hook", issue=True)


@pytest.fixture
def run_edit(django_capture_on_commit_callbacks):
    """Send a request, run the tasks it queues, and return every message as (task, bytes, kwargs).

    With `before_tasks`, that is called between the request and its tasks.
    """

    def run(method, url, data, before_tasks=None):
        messages, queue = [], []

        def publish(task, args=None, kwargs=None, **options):
            body = dumps([args or [], kwargs or {}])
            messages.append((task.name.rsplit(".", 1)[-1], len(body), loads(body)[1]))
            queue.append((task, body))

        with mock.patch.object(Task, "apply_async", publish):
            with django_capture_on_commit_callbacks(execute=True):
                response = method(url, data, format="json")
            assert response.status_code in (200, 201, 204), response.data
            if before_tasks:
                before_tasks()
            while queue:
                task, body = queue.pop(0)
                if task.name.rsplit(".", 1)[-1] in EDIT_TASKS:
                    args, kwargs = loads(body)
                    task.run(*args, **kwargs)
        return messages

    return run


def app_url(issue):
    return f"/api/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}/"


def names(messages):
    return [name for name, _, _ in messages]


def mention_notifications(user):
    return Notification.objects.filter(receiver=user, sender="in_app:issue_activities:mentioned").count()


def notified(user):
    """The activity in the one notification and the one email log a mention gives."""
    notification = Notification.objects.get(receiver=user)
    email = EmailNotificationLog.objects.get(receiver=user)
    assert notification.sender == "in_app:issue_activities:mentioned"
    assert email.data["issue_activity"]["field"] == "mention"
    return notification.data["issue_activity"], email.data["issue_activity"]


def mentioned(issue):
    return set(IssueMention.objects.filter(issue=issue).values_list("mention_id", flat=True))


class TestUnrelatedEdit:
    def test_a_priority_edit_publishes_under_10_kb(self, session_client, issue, run_edit):
        messages = run_edit(session_client.patch, app_url(issue), {"priority": "high"})

        assert sum(size for _, size, _ in messages) < 10_000
        activity = IssueActivity.objects.get(issue=issue, field="priority")
        assert (activity.old_value, activity.new_value) == ("none", "high")

    def test_five_labels_publish_under_10_kb(self, session_client, issue, project, run_edit):
        labels = [
            Label.objects.create(name=f"label {n}", project=project, workspace=project.workspace) for n in range(5)
        ]
        messages = run_edit(session_client.patch, app_url(issue), {"label_ids": [str(label.id) for label in labels]})

        assert sum(size for _, size, _ in messages) < 10_000
        assert IssueActivity.objects.filter(issue=issue, field="labels").count() == 5

    @pytest.mark.parametrize("data", [{"priority": "high"}, {"description_json": {"type": "doc"}}, {}])
    def test_it_keeps_mentions_and_stores_no_version(self, session_client, issue, member, run_edit, data):
        messages = run_edit(session_client.patch, app_url(issue), data)

        assert mentioned(issue) == {member.id}
        assert "issue_description_version_task" not in names(messages)
        assert not IssueDescriptionVersion.objects.filter(issue=issue).exists()

    def test_the_mentions_filter_still_finds_the_item(self, session_client, issue, member, run_edit):
        run_edit(session_client.patch, app_url(issue), {"priority": "high"})

        response = session_client.get(
            f"/api/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/issues/",
            {"filters": json.dumps({"mention_id__in": str(member.id)})},
        )
        assert [str(row["id"]) for row in response.data["results"]] == [str(issue.id)]

    def test_the_public_api_keeps_mentions(self, api_key_client, issue, member, run_edit):
        url = f"/api/v1/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/work-items/{issue.id}/"
        run_edit(api_key_client.patch, url, {"priority": "high"})

        assert mentioned(issue) == {member.id}

    def test_an_intake_edit_keeps_mentions(self, session_client, issue, member, project, run_edit):
        scope = {"project": project, "workspace": project.workspace}
        intake = Intake.objects.create(name="Intake", **scope)
        IntakeIssue.objects.create(intake=intake, issue=issue, **scope)
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{issue.id}/"
        run_edit(session_client.patch, url, {"issue": {"priority": "high"}})

        assert mentioned(issue) == {member.id}
        assert not IssueDescriptionVersion.objects.filter(issue=issue).exists()


class TestDescriptionEdit:
    @pytest.mark.parametrize("description", ["<p>Nobody</p>", "<p></p>", ""])
    def test_removing_a_mention_deletes_its_row(self, session_client, issue, run_edit, description):
        run_edit(session_client.patch, app_url(issue), {"description_html": description})

        assert mentioned(issue) == set()
        version = IssueDescriptionVersion.objects.get(issue=issue)
        issue.refresh_from_db()
        assert version.description_html == issue.description_html

    def test_a_markdown_description_deletes_the_rows(self, api_key_client, issue, run_edit):
        url = f"/api/v1/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/work-items/{issue.id}/"
        run_edit(api_key_client.patch, url, {"description_markdown": "Nobody"})

        assert mentioned(issue) == set()

    def test_an_unchanged_description_stores_no_version(self, session_client, issue, member, run_edit):
        run_edit(session_client.patch, app_url(issue), {"description_html": issue.description_html, "name": "New"})

        assert mentioned(issue) == {member.id}
        assert not IssueDescriptionVersion.objects.filter(issue=issue).exists()
        assert set(IssueActivity.objects.filter(issue=issue).values_list("field", flat=True)) == {"name"}

    def test_a_new_mention_is_recorded_and_notified(self, session_client, issue, member, run_edit):
        IssueMention.objects.filter(issue=issue).delete()
        Issue.objects.filter(pk=issue.pk).update(description_html="<p>Nobody</p>")
        run_edit(session_client.patch, app_url(issue), {"description_html": f"<p>Hi {mention(member)}</p>"})

        assert mentioned(issue) == {member.id}
        assert mention_notifications(member) == 1

    def test_an_epic_reports_a_mention_once(self, session_client, project, member, create_user, run_edit):
        # Epic edits send no previous description, so every mention looks new.
        epic_type = IssueType.objects.get(workspace=project.workspace, system_key="epic")
        epic = Issue(name="Epic", project=project, workspace=project.workspace, type=epic_type)
        epic.save(created_by_id=create_user.id)
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/epics/{epic.id}/"
        # The new name gives each edit an activity of its own; what is under test is the second mention row.
        for text in ("one", "two"):
            run_edit(session_client.patch, url, {"name": text, "description_html": f"<p>{mention(member)}</p>"})

        assert mentioned(epic) == {member.id}
        assert mention_notifications(member) == 1

    def test_a_mention_added_again_after_a_silent_removal_is_notified(
        self, session_client, api_key_client, issue, member, project, run_edit
    ):
        # The public intake edit runs no notifications task, so the row stays.
        Project.objects.filter(pk=project.pk).update(intake_view=True)
        scope = {"project": project, "workspace": project.workspace}
        IntakeIssue.objects.create(intake=Intake.objects.create(name="Intake", **scope), issue=issue, **scope)
        intake_url = f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{issue.id}/"

        run_edit(session_client.patch, app_url(issue), {"priority": "high"})
        run_edit(api_key_client.patch, intake_url, {"issue": {"description_html": "<p>Nobody</p>"}})
        assert mention_notifications(member) == 0
        run_edit(session_client.patch, app_url(issue), {"name": "New", "description_html": f"<p>{mention(member)}</p>"})

        assert mention_notifications(member) == 1
        assert mentioned(issue) == {member.id}

    def test_a_mention_added_again_is_notified_when_its_task_runs_first(self, session_client, issue, member, run_edit):
        def add_again():
            run_edit(
                session_client.patch, app_url(issue), {"name": "New", "description_html": f"<p>{mention(member)}</p>"}
            )

        run_edit(session_client.patch, app_url(issue), {"priority": "high"})
        run_edit(session_client.patch, app_url(issue), {"description_html": "<p>Nobody</p>"}, before_tasks=add_again)

        assert mention_notifications(member) == 1


class TestMentionWhileEditing:
    """Consecutive description edits by one person share an activity, so a mention can come without one (#763)."""

    @pytest.fixture
    def item(self, project, create_user):
        item = Issue(name="Plain", project=project, workspace=project.workspace, description_html="<p>Start</p>")
        item.save(created_by_id=create_user.id)
        return item

    def test_the_second_edit_notifies_everyone_it_mentions(
        self, session_client, item, member, second_member, create_user, run_edit
    ):
        run_edit(session_client.patch, app_url(item), {"description_html": "<p>hello</p>"})
        text = f"<p>hello {mention(member)} {mention(second_member)}</p>"
        run_edit(session_client.patch, app_url(item), {"description_html": text})

        activity = IssueActivity.objects.get(issue=item)
        assert mentioned(item) == {member.id, second_member.id}
        for user in (member, second_member):
            in_app, email = notified(user)
            assert in_app["field"] == "description"
            for data in (in_app, email):
                assert (data["id"], data["verb"], data["actor"]) == (str(activity.id), "updated", str(create_user.id))
                # The shared activity still holds the text of the first edit.
                assert data["old_value"] == "<p>hello</p>"
                assert str(user.id) in data["new_value"]
                assert (data["old_identifier"], data["new_identifier"]) == (None, None)

    def test_the_email_shows_the_text_with_the_mention(self, session_client, item, member, create_user, run_edit):
        for text in ("hello", f"see this {mention(member)}"):
            run_edit(session_client.patch, app_url(item), {"description_html": f"<p>{text}</p>"})

        log = EmailNotificationLog.objects.get(receiver=member)
        with mock.patch("plane.bgtasks.email_notification_task.enqueue_rendered_email") as enqueue:
            send_email_notification(str(item.id), {str(create_user.id): [log.data]}, str(member.id), [str(log.id)])
        assert "see this @mentioned" in enqueue.call_args.kwargs["html_body"]

    def test_without_the_email_preference_only_the_app_notifies(self, session_client, item, member, run_edit):
        UserNotificationPreference.objects.filter(user=member).update(mention=False)
        for text in ("hello", mention(member)):
            run_edit(session_client.patch, app_url(item), {"description_html": f"<p>{text}</p>"})

        assert mention_notifications(member) == 1
        assert not EmailNotificationLog.objects.filter(receiver=member).exists()

    def test_the_first_edit_of_an_item_without_activity(self, session_client, item, member, run_edit):
        assert not IssueActivity.objects.filter(issue=item).exists()
        run_edit(session_client.patch, app_url(item), {"description_html": f"<p>{mention(member)}</p>"})

        assert mentioned(item) == {member.id}
        for data in notified(member):
            assert data["id"] == str(IssueActivity.objects.get(issue=item).id)
            assert data["old_value"] == "<p>Start</p>"
            assert str(member.id) in data["new_value"]

    def test_a_subscriber_gets_the_mention_only(self, session_client, item, member, project, run_edit):
        IssueSubscriber.objects.create(issue=item, subscriber=member, project=project, workspace=project.workspace)
        for text in ("hello", mention(member)):
            run_edit(session_client.patch, app_url(item), {"description_html": f"<p>{text}</p>"})

        notified(member)
        assert IssueSubscriber.objects.filter(issue=item, subscriber=member).count() == 1

    @pytest.mark.parametrize("description_first", [True, False])
    @pytest.mark.parametrize("earlier_edit", [True, False])
    def test_other_changes_in_the_same_edit_are_not_the_mention(
        self, session_client, item, member, run_edit, description_first, earlier_edit
    ):
        if earlier_edit:
            run_edit(session_client.patch, app_url(item), {"description_html": "<p>Start again</p>"})
        data = {"description_html": f"<p>{mention(member)}</p>", "name": "New", "priority": "high"}
        if not description_first:
            data = dict(reversed(data.items()))
        run_edit(session_client.patch, app_url(item), data)

        for activity in notified(member):
            assert activity["id"] == str(IssueActivity.objects.get(issue=item, field="description").id)
            assert str(member.id) in activity["new_value"]
            assert activity["old_value"].startswith("<p>Start")

    def test_an_epic_edited_twice(self, session_client, project, member, create_user, run_edit):
        epic_type = IssueType.objects.get(workspace=project.workspace, system_key="epic")
        epic = Issue(name="Epic", project=project, workspace=project.workspace, type=epic_type)
        epic.save(created_by_id=create_user.id)
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/epics/{epic.id}/"
        for text in ("one", f"two {mention(member)}", f"three {mention(member)}"):
            run_edit(session_client.patch, url, {"description_html": f"<p>{text}</p>"})

        assert mentioned(epic) == {member.id}
        assert "two" in notified(member)[0]["new_value"]

    def test_a_comment_mention_is_unchanged(self, session_client, item, member, run_edit):
        run_edit(session_client.patch, app_url(item), {"description_html": "<p>hello</p>"})
        text = f"<p>look {mention(member)}</p>"
        run_edit(session_client.post, f"{app_url(item)}comments/", {"comment_html": text})

        in_app, email = notified(member)
        comment = IssueActivity.objects.get(issue=item, field="comment")
        assert in_app["field"] == "comment"
        for data in (in_app, email):
            assert (data["id"], data["new_value"]) == (str(comment.id), comment.new_value)
        assert mentioned(item) == set()


class TestMentionInANewItem:
    """Creating an item records no description activity; its mentions refer to the "created" one (#769)."""

    @staticmethod
    def items_url(project, api=False):
        if api:
            return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/work-items/"
        return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/"

    @staticmethod
    def check(user, issue, author):
        """The user has one notification and one email, and both show the description of the new item."""
        activity = IssueActivity.objects.get(issue=issue, verb="created", field=None)
        in_app, email = notified(user)
        assert in_app["field"] == "description"
        for data in (in_app, email):
            assert (data["id"], data["verb"], data["actor"]) == (str(activity.id), "created", str(author.id))
            assert data["new_value"] == issue.description_html
            assert (data["old_value"], data["old_identifier"], data["new_identifier"]) == ("None", None, None)

    @pytest.fixture
    def intake(self, project):
        Project.objects.filter(pk=project.pk).update(intake_view=True)
        return Intake.objects.create(name="Intake", project=project, workspace=project.workspace)

    @pytest.mark.parametrize("assigned", [[], ["second"], ["mentioned"], ["mentioned", "second"]])
    def test_everyone_mentioned_is_notified_once(
        self, session_client, project, member, second_member, create_user, run_edit, assigned
    ):
        assignees = User.objects.filter(username__in=assigned).values_list("id", flat=True)
        data = {
            "name": "New",
            "priority": "high",
            "description_html": f"<p>hi {mention(member)} {mention(create_user)}</p>",
            "assignee_ids": [str(pk) for pk in assignees],
        }
        run_edit(session_client.post, self.items_url(project), data)

        issue = Issue.objects.get(name="New")
        self.check(member, issue, create_user)
        assert mentioned(issue) == {member.id, create_user.id}
        assert not Notification.objects.filter(receiver=create_user).exists()
        assert not EmailNotificationLog.objects.filter(receiver=create_user).exists()
        assert mention_notifications(second_member) == 0

    def test_two_people_in_a_sub_item(self, session_client, issue, member, second_member, create_user, run_edit):
        text = f"<p>{mention(member)} {mention(second_member)}</p>"
        data = {"name": "Child", "parent_id": str(issue.id), "description_html": text}
        run_edit(session_client.post, self.items_url(issue.project), data)

        for user in (member, second_member):
            self.check(user, Issue.objects.get(name="Child"), create_user)

    def test_the_email_shows_the_description(self, session_client, project, member, create_user, run_edit):
        data = {"name": "New", "description_html": f"<p>see this {mention(member)}</p>"}
        run_edit(session_client.post, self.items_url(project), data)

        log = EmailNotificationLog.objects.get(receiver=member)
        with mock.patch("plane.bgtasks.email_notification_task.enqueue_rendered_email") as enqueue:
            send_email_notification(
                log.entity_identifier, {str(create_user.id): [log.data]}, str(member.id), [str(log.id)]
            )
        assert "see this @mentioned" in enqueue.call_args.kwargs["html_body"]

    def test_without_the_email_preference_only_the_app_notifies(self, session_client, project, member, run_edit):
        UserNotificationPreference.objects.filter(user=member).update(mention=False)
        run_edit(
            session_client.post,
            self.items_url(project),
            {"name": "New", "description_html": f"<p>{mention(member)}</p>"},
        )

        assert mention_notifications(member) == 1
        assert not EmailNotificationLog.objects.filter(receiver=member).exists()

    @pytest.mark.parametrize("who", ["guest", "outsider"])
    def test_nobody_who_may_not_see_the_item_is_notified(
        self, session_client, project, member, second_member, run_edit, who
    ):
        membership = ProjectMember.objects.filter(project=project, member=second_member)
        if who == "guest":
            membership.update(role=5)
            Project.objects.filter(pk=project.pk).update(guest_view_all_features=False)
        else:
            membership.delete()
        text = f"<p>{mention(member)} {mention(second_member)}</p>"
        run_edit(session_client.post, self.items_url(project), {"name": "New", "description_html": text})

        assert mention_notifications(member) == 1
        assert not Notification.objects.filter(receiver=second_member).exists()
        assert not EmailNotificationLog.objects.filter(receiver=second_member).exists()
        assert not IssueSubscriber.objects.filter(subscriber=second_member).exists()

    def test_the_next_edit_notifies_only_who_is_new(
        self, session_client, project, member, second_member, create_user, run_edit
    ):
        text = f"<p>one {mention(member)}</p>"
        run_edit(session_client.post, self.items_url(project), {"name": "New", "description_html": text})
        issue = Issue.objects.get(name="New")
        text = f"<p>two {mention(member)} {mention(second_member)}</p>"
        run_edit(session_client.patch, app_url(issue), {"description_html": text})

        self.check(member, issue, create_user)
        assert notified(second_member)[0]["verb"] == "updated"

    def test_an_edit_whose_tasks_run_first(self, session_client, project, member, create_user, run_edit):
        text = f"<p>one {mention(member)}</p>"

        def edit():
            issue = Issue.objects.get(name="New")
            run_edit(session_client.patch, app_url(issue), {"description_html": text.replace("one", "two")})

        data = {"name": "New", "description_html": text}
        run_edit(session_client.post, self.items_url(project), data, before_tasks=edit)

        activity = IssueActivity.objects.get(verb="created", field=None)
        for data in notified(member):
            assert (data["id"], data["new_value"]) == (str(activity.id), text)

    def test_the_public_api(self, api_key_client, project, member, create_user, run_edit):
        data = {"name": "New", "description_html": f"<p>hi {mention(member)}</p>"}
        run_edit(api_key_client.post, self.items_url(project, api=True), data)

        self.check(member, Issue.objects.get(name="New"), create_user)

    def test_public_api_markdown_mentions_nobody(self, api_key_client, project, member, run_edit):
        data = {"name": "New", "description_markdown": f"hi {mention(member)} @mentioned"}
        run_edit(api_key_client.post, self.items_url(project, api=True), data)

        assert not mentioned(Issue.objects.get(name="New"))
        assert not Notification.objects.exists()

    def test_an_epic_and_its_next_edit(self, session_client, project, member, create_user, run_edit):
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/epics/"
        run_edit(session_client.post, url, {"name": "New", "description_html": f"<p>one {mention(member)}</p>"})
        epic = Issue.objects.get(name="New")
        run_edit(session_client.patch, f"{url}{epic.id}/", {"description_html": f"<p>two {mention(member)}</p>"})

        self.check(member, epic, create_user)

    def test_a_draft_notifies_when_it_becomes_an_item(self, session_client, project, member, create_user, run_edit):
        base = f"/api/workspaces/{project.workspace.slug}"
        data = {"name": "New", "project_id": str(project.id), "description_html": f"<p>hi {mention(member)}</p>"}
        run_edit(session_client.post, f"{base}/draft-issues/", data)
        assert not Notification.objects.exists()
        run_edit(session_client.post, f"{base}/draft-to-issue/{DraftIssue.objects.get().id}/", data)

        self.check(member, Issue.objects.get(name="New"), create_user)

    def test_intake_in_the_app_and_its_next_edit(self, session_client, project, intake, member, create_user, run_edit):
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/"
        run_edit(session_client.post, url, {"issue": {"name": "New", "description_html": f"<p>{mention(member)}</p>"}})

        issue = Issue.objects.get(name="New")
        self.check(member, issue, create_user)
        assert mentioned(issue) == {member.id}
        run_edit(
            session_client.patch, f"{url}{issue.id}/", {"issue": {"description_html": f"<p>two {mention(member)}</p>"}}
        )
        assert mention_notifications(member) == 1

    def test_public_intake_notifies_nobody(self, session_client, api_key_client, project, intake, member, run_edit):
        # Neither asks for notifications, whatever the item contains.
        data = {"issue": {"name": "New", "description_html": f"<p>{mention(member)}</p>"}}
        url = f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/"
        run_edit(api_key_client.post, url, data)
        board = DeployBoard.objects.create(
            entity_name="project",
            entity_identifier=project.id,
            project=project,
            workspace=project.workspace,
            intake=intake,
        )
        url = f"/api/public/anchor/{board.anchor}/intakes/{intake.id}/intake-issues/"
        run_edit(session_client.post, url, data)

        assert Issue.objects.filter(name="New").count() == 2
        assert not Notification.objects.exists()
        assert not EmailNotificationLog.objects.exists()


class TestWebhookTasks:
    def test_no_webhook_queues_no_webhook_activity(self, session_client, issue, run_edit):
        messages = run_edit(session_client.patch, app_url(issue), {"priority": "high", "name": "New"})

        assert "model_activity" in names(messages)
        assert "webhook_activity" not in names(messages)

    @pytest.mark.parametrize("change", [{"is_active": False}, {"issue": False}])
    def test_a_webhook_for_something_else_queues_none(self, session_client, issue, webhook, run_edit, change):
        Webhook.objects.filter(pk=webhook.pk).update(**change)
        messages = run_edit(session_client.patch, app_url(issue), {"priority": "high"})

        assert "webhook_activity" not in names(messages)

    def test_a_webhook_created_just_before_the_edit_fires_per_field(self, session_client, issue, webhook, run_edit):
        messages = run_edit(session_client.patch, app_url(issue), {"priority": "high", "name": "New"})

        sent = [kwargs for name, _, kwargs in messages if name == "webhook_send_task"]
        assert {(m["activity"]["field"], m["activity"]["old_value"], m["activity"]["new_value"]) for m in sent} == {
            ("priority", "none", "high"),
            ("name", "Item", "New"),
        }
        assert all(m["event_data"]["description_html"].startswith("<p>lorem") for m in sent)

    def test_a_webhook_switched_off_after_the_check_gets_nothing(self, session_client, issue, webhook, run_edit):
        from plane.bgtasks.webhook_task import webhook_activity

        queue_activity = webhook_activity.delay

        def switch_off_then_queue(**kwargs):
            Webhook.objects.filter(pk=webhook.pk).update(is_active=False)
            queue_activity(**kwargs)

        with mock.patch.object(webhook_activity, "delay", switch_off_then_queue):
            messages = run_edit(session_client.patch, app_url(issue), {"priority": "high"})

        assert "webhook_activity" in names(messages)
        assert "webhook_send_task" not in names(messages)

    def test_two_webhooks_get_the_same_payload_built_once(self, session_client, issue, webhook, run_edit):
        from plane.bgtasks import webhook_task

        Webhook.objects.create(workspace=issue.workspace, url="https://example.org/hook", issue=True)
        with mock.patch.object(webhook_task, "get_model_data", wraps=webhook_task.get_model_data) as get_model_data:
            messages = run_edit(session_client.patch, app_url(issue), {"priority": "high"})

        first, second = [kwargs for name, _, kwargs in messages if name == "webhook_send_task"]
        assert first.pop("webhook_id") != second.pop("webhook_id")
        assert first == second
        assert [call.kwargs["event"] for call in get_model_data.call_args_list] == ["issue", "user"]


def test_the_notifications_message_differs_from_the_history_only_in_its_details(issue, create_user):
    activity = IssueActivity.objects.create(
        issue=issue, project=issue.project, workspace=issue.workspace, actor=create_user, field="priority"
    )
    slim = json.loads(json.dumps(NotificationActivitySerializer(activity).data, default=str))
    full = json.loads(json.dumps(IssueActivitySerializer(activity).data, default=str))

    assert slim.pop("issue_detail") == {"id": str(issue.id)}
    assert slim == {key: value for key, value in full.items() if key in slim}
    assert set(full) - set(slim) == {
        "actor_detail",
        "issue_detail",
        "project_detail",
        "workspace_detail",
        "source_data",
    }
