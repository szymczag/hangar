# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``copy_sub_items_from``: a new work item that starts with another one's sub-work items.

The dialog of "Make a copy" sends the key with the ordinary create request. The
new work item and its sub-work items are committed together, and each sub-work
item announces itself like one created by hand.
"""

import json
from datetime import date, datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from freezegun import freeze_time
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import (
    Cycle,
    CycleIssue,
    Estimate,
    EstimatePoint,
    Issue,
    IssueActivity,
    IssueAssignee,
    IssueLabel,
    IssueLink,
    IssueSubscriber,
    IssueType,
    Label,
    Notification,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.db.models.issue_type import ProjectIssueType
from plane.ext.models import (
    IssueProperty,
    IssuePropertyOption,
    IssuePropertyValue,
    TrainerProfile,
    WorkshopChecklistItem,
    WorkshopChecklistOrigin,
    WorkshopChecklistTemplate,
)
from plane.ext.services.issue_types import ensure_project_system_types, ensure_project_workshop_type
from plane.throttles.asset import IssueCopyRateThrottle

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

SERVICE = "plane.ext.services.sub_item_copy"
TASKS = {
    "activity": "plane.bgtasks.issue_activities_task.issue_activity.delay",
    "webhook": "plane.bgtasks.webhook_task.model_activity.delay",
    "version": "plane.bgtasks.issue_description_version_task.issue_description_version_task.delay",
    "images": "plane.bgtasks.copy_s3_object.copy_s3_objects_of_description_and_assets.delay",
}


@pytest.fixture
def tasks():
    """The background tasks, by name; none reaches a broker."""
    patches = {name: mock.patch(target) for name, target in TASKS.items()}
    started = SimpleNamespace(**{name: patch.start() for name, patch in patches.items()})
    yield started
    for patch in patches.values():
        patch.stop()


@pytest.fixture(autouse=True)
def _no_broker(tasks):
    with mock.patch("plane.db.mixins.soft_delete_related_objects"):
        yield


def _make_project(workspace, owner, identifier="CPY"):
    project = Project.objects.create(
        name=f"Project {identifier}", identifier=identifier, workspace=workspace, created_by=owner
    )
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    State.objects.create(name="Todo", group="unstarted", project=project, workspace=workspace, default=True)
    ensure_project_system_types(project)
    return project


@pytest.fixture
def project(workspace, create_user):
    return _make_project(workspace, create_user)


@pytest.fixture
def done(workspace, project):
    return State.objects.create(name="Done", group="completed", project=project, workspace=workspace)


def _member(workspace, project, role=15, *, active=True):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}", display_name=uid)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role, is_active=active)
    return user


def _item(project, name="Item", **fields):
    return Issue.objects.create(name=name, project=project, workspace=project.workspace, **fields)


def _assign(issue, *users):
    for user in users:
        IssueAssignee.objects.create(issue=issue, assignee=user, project=issue.project, workspace=issue.workspace)


def _model(project, count=3):
    parent = _item(project, "Onboarding")
    return parent, [_item(project, f"Step {number}", parent=parent) for number in range(count)]


def _url(project):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/"


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def copy(create_user, project, django_capture_on_commit_callbacks):
    def send(source, *, user=None, into=None, commit=True, **fields):
        payload = {"name": "Copy", "copy_sub_items_from": str(getattr(source, "id", source)), **fields}
        with django_capture_on_commit_callbacks(execute=commit):
            return _client(user or create_user).post(_url(into or project), payload, format="json")

    return send


def _children(response):
    return list(Issue.objects.filter(parent_id=response.data["id"]).order_by("created_at", "sequence_id"))


# --- What is copied ---------------------------------------------------------


class TestFields:
    def test_a_sub_item_keeps_its_content_and_starts_as_new_work(
        self, copy, workspace, project, done, create_user, tasks
    ):
        parent = _item(project, "Onboarding")
        estimate = Estimate.objects.create(name="Points", project=project, workspace=workspace)
        point = EstimatePoint.objects.create(estimate=estimate, key=1, value="3", project=project, workspace=workspace)
        source = _item(
            project,
            "Order a laptop",
            parent=parent,
            description_html="<p>Ask <b>IT</b></p>",
            priority="high",
            estimate_point=point,
            state=done,
            start_date=date(2026, 1, 1),
            target_date=date(2026, 1, 2),
        )
        colleague = _member(workspace, project)
        _assign(source, colleague)
        label = Label.objects.create(name="hr", project=project, workspace=workspace)
        IssueLabel.objects.create(issue=source, label=label, project=project, workspace=workspace)
        IssueLink.objects.create(issue=source, url="https://hangar.test", project=project, workspace=workspace)
        cycle = Cycle.objects.create(name="C", project=project, workspace=workspace, owned_by=create_user)
        CycleIssue.objects.create(issue=source, cycle=cycle, project=project, workspace=workspace)

        response = copy(parent)

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["sub_issues_count"] == 1
        assert response.data["skipped_assignees"] == 0
        (child,) = _children(response)
        assert child.id != source.id
        assert (child.name, child.description_html, child.priority) == (
            "Order a laptop",
            "<p>Ask <b>IT</b></p>",
            "high",
        )
        assert child.description_stripped == "Ask IT"
        assert child.estimate_point_id == point.id
        assert child.type.system_key == IssueType.SystemKey.TASK
        assert child.state.default and child.completed_at is None
        assert child.start_date is None and child.target_date is None
        assert child.created_by_id == create_user.id
        assert list(child.issue_assignee.values_list("assignee_id", flat=True)) == [colleague.id]
        assert list(child.label_issue.values_list("label_id", flat=True)) == [label.id]
        assert not IssueLink.objects.filter(issue=child).exists()
        assert not CycleIssue.objects.filter(issue=child).exists()
        source.refresh_from_db()
        assert source.parent_id == parent.id and source.state_id == done.id

    def test_the_order_is_the_order_of_the_source(self, copy, project):
        parent, sources = _model(project, 5)
        # Written out of number order, as a moved or imported item can be.
        Issue.objects.filter(pk=sources[4].pk).update(created_at=sources[0].created_at - timedelta(days=1))

        response = copy(parent)

        children = _children(response)
        assert [child.name for child in children] == ["Step 4", "Step 0", "Step 1", "Step 2", "Step 3"]
        numbers = [child.sequence_id for child in children]
        assert numbers == list(range(numbers[0], numbers[0] + 5))
        by_hand = sorted(children, key=lambda child: child.sort_order)
        assert [child.name for child in by_hand] == ["Step 0", "Step 1", "Step 2", "Step 3", "Step 4"]

    def test_only_direct_sub_items_of_the_list_are_copied(self, copy, workspace, project, create_user):
        parent, (listed, *others) = _model(project, 5)
        _item(project, "Grandchild", parent=listed)
        Issue.objects.filter(pk=others[0].pk).update(archived_at=timezone.now().date())
        Issue.objects.filter(pk=others[1].pk).update(is_draft=True)
        Issue.objects.filter(pk=others[2].pk).update(deleted_at=timezone.now())
        triage = State.all_state_objects.create(
            name="Triage", group="triage", is_triage=True, project=project, workspace=workspace
        )
        Issue.objects.filter(pk=others[3].pk).update(state=triage)
        elsewhere = _make_project(workspace, create_user, "ELS")
        _item(elsewhere, "Elsewhere", parent=parent)

        response = copy(parent)

        (child,) = _children(response)
        assert child.name == "Step 0"
        assert not Issue.objects.filter(parent=child).exists()

    def test_the_description_is_sanitised_like_a_new_one(self, copy, project):
        parent, (source,) = _model(project, 1)
        Issue.objects.filter(pk=source.pk).update(
            description_html='<p onclick="x()">Hi</p><script>alert(1)</script>', description_binary=b"old"
        )

        (child,) = _children(copy(parent))

        assert child.description_html == "<p>Hi</p>"
        assert child.description_binary is None

    def test_people_who_cannot_hold_work_are_left_out_and_counted(self, copy, workspace, project, create_user):
        project.default_assignee = create_user
        project.save()
        parent, (first, second, _) = _model(project)
        member = _member(workspace, project)
        guest = _member(workspace, project, role=5)
        former = _member(workspace, project, active=False)
        _assign(first, member, guest)
        _assign(second, former)

        response = copy(parent)

        assert response.data["skipped_assignees"] == 2
        held = [list(child.issue_assignee.values_list("assignee_id", flat=True)) for child in _children(response)]
        # Nor does the project's default assignee step in.
        assert held == [[member.id], [], []]

    def test_a_type_the_project_no_longer_offers_becomes_the_default(self, copy, workspace, project):
        kept, retired = (IssueType.objects.create(workspace=workspace, name=name) for name in ("Bug", "Old"))
        for issue_type in (kept, retired):
            ProjectIssueType.objects.create(project=project, issue_type=issue_type)
        parent = _item(project)
        _item(project, "a", parent=parent, type=kept)
        _item(project, "b", parent=parent, type=retired)
        IssueType.objects.filter(pk=retired.pk).update(is_active=False)

        first, second = _children(copy(parent))

        assert first.type_id == kept.id
        assert second.type.system_key == IssueType.SystemKey.TASK

    def test_labels_and_estimates_of_another_project_stay_behind(self, copy, workspace, project, create_user):
        other = _make_project(workspace, create_user, "OTH")
        estimate = Estimate.objects.create(name="Points", project=other, workspace=workspace)
        point = EstimatePoint.objects.create(estimate=estimate, key=1, value="3", project=other, workspace=workspace)
        parent = _item(project)
        source = _item(project, "a", parent=parent, estimate_point=point)
        for home, name in ((project, "ours"), (other, "theirs")):
            label = Label.objects.create(name=name, project=home, workspace=workspace)
            IssueLabel.objects.create(issue=source, label=label, project=project, workspace=workspace)

        (child,) = _children(copy(parent))

        assert child.estimate_point_id is None
        assert list(IssueLabel.objects.filter(issue=child).values_list("label__name", flat=True)) == ["ours"]

    def test_custom_property_values_follow_their_rules(self, copy, workspace, project):
        bug, other = (IssueType.objects.create(workspace=workspace, name=name) for name in ("Bug", "Other"))
        for issue_type in (bug, other):
            ProjectIssueType.objects.create(project=project, issue_type=issue_type)

        def prop(name, kind, issue_type=bug, **extra):
            return IssueProperty.objects.create(
                workspace=workspace, issue_type=issue_type, display_name=name, property_type=kind, **extra
            )

        text, option = prop("Text", "text"), prop("Pick", "select")
        person, required = prop("Person", "member"), prop("Must", "text", is_required=True)
        off, stale = prop("Off", "text", is_active=False), prop("Stale", "text", issue_type=other)
        choice = IssuePropertyOption.objects.create(workspace=workspace, property=option, name="A")
        removed, removed_pick = prop("Removed", "text"), prop("Removed pick", "select")
        gone = IssuePropertyOption.objects.create(workspace=workspace, property=removed_pick, name="B")
        former = _member(workspace, project, active=False)
        member = _member(workspace, project)
        parent = _item(project)
        source = _item(project, "a", parent=parent, type=bug)
        for held, value in (
            (text, {"value_text": "hello"}),
            (option, {"value_option": choice}),
            (person, {"value_member": former}),
            (person, {"value_member": member}),
            (off, {"value_text": "off"}),
            (stale, {"value_text": "stale"}),
            (removed, {"value_text": "removed"}),
            (removed_pick, {"value_option": gone}),
        ):
            IssuePropertyValue.objects.create(
                workspace=workspace, project=project, issue=source, property=held, **value
            )
        # Deleted rows whose values are still there: the cleanup runs later.
        IssueProperty.objects.filter(pk=removed.pk).update(deleted_at=timezone.now())
        IssuePropertyOption.objects.filter(pk=gone.pk).update(deleted_at=timezone.now())

        response = copy(parent)

        # The missing required value ("Must") does not stop the copy.
        assert response.status_code == status.HTTP_201_CREATED, response.data
        (child,) = _children(response)
        values = {
            (value.property_id, value.value_text, value.value_option_id, value.value_member_id)
            for value in IssuePropertyValue.objects.filter(issue=child)
        }
        assert values == {
            (text.id, "hello", None, None),
            (option.id, None, choice.id, None),
            (person.id, None, None, member.id),
        }
        assert not IssuePropertyValue.objects.filter(issue=child, property=required).exists()


# --- Who may copy, and from where -------------------------------------------


class TestScope:
    def test_without_the_key_nothing_is_copied(self, copy, create_user, project, tasks):
        _model(project)
        response = _client(create_user).post(_url(project), {"name": "Plain"}, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert "skipped_assignees" not in response.data
        assert _children(response) == []
        response = _client(create_user).post(
            _url(project), {"name": "Plain", "copy_sub_items_from": None}, format="json"
        )
        assert response.status_code == status.HTTP_201_CREATED

    def test_a_source_without_sub_items_gives_a_plain_copy(self, copy, project):
        response = copy(_item(project))
        assert response.status_code == status.HTTP_201_CREATED
        assert not response.data["sub_issues_count"]

    @pytest.mark.parametrize("case", ["other project", "deleted", "unknown", "other project's url"])
    def test_the_source_must_be_in_the_project_of_the_copy(self, copy, workspace, project, create_user, case):
        elsewhere = _make_project(workspace, create_user, "ELS")
        source, _ = _model(elsewhere if case == "other project" else project)
        into = elsewhere if case == "other project's url" else project
        if case == "deleted":
            Issue.objects.filter(pk=source.pk).update(deleted_at=timezone.now())
        before = Issue.all_objects.count()

        response = copy(uuid4() if case == "unknown" else source, into=into)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "The work item to copy sub-work items from was not found."}
        assert Issue.all_objects.count() == before

    def test_a_value_that_is_no_id_is_refused(self, copy):
        assert copy("nonsense").status_code == status.HTTP_400_BAD_REQUEST

    def test_a_member_may_copy_and_a_guest_may_not(self, copy, workspace, project):
        parent, _ = _model(project)
        assert copy(parent, user=_member(workspace, project)).status_code == status.HTTP_201_CREATED
        assert copy(parent, user=_member(workspace, project, role=5)).status_code == status.HTTP_403_FORBIDDEN

    def test_the_public_api_ignores_the_key(self, api_key_client, project):
        parent, _ = _model(project)
        with mock.patch("plane.api.views.issue.issue_activity"), mock.patch("plane.api.views.issue.model_activity"):
            response = api_key_client.post(
                f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/issues/",
                {"name": "Copy", "copy_sub_items_from": str(parent.id)},
                format="json",
            )
        assert response.status_code == status.HTTP_201_CREATED
        assert not Issue.objects.filter(parent_id=response.data["id"]).exists()

    def test_the_epic_route_ignores_the_key(self, create_user, project, tasks):
        parent, _ = _model(project)
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/epics/"
        with mock.patch("plane.ext.views.epic.issue_activity.delay"):
            response = _client(create_user).post(
                url, {"name": "Epic", "copy_sub_items_from": str(parent.id)}, format="json"
            )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert not Issue.objects.filter(parent_id=response.data["id"]).exists()
        tasks.images.assert_not_called()

    def test_an_edit_ignores_the_key(self, create_user, project):
        parent, _ = _model(project)
        target = _item(project)
        response = _client(create_user).patch(
            f"{_url(project)}{target.id}/", {"copy_sub_items_from": str(parent.id)}, format="json"
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not Issue.objects.filter(parent=target).exists()

    def test_an_epic_is_copied_with_its_sub_items(self, copy, project):
        epic = ProjectIssueType.objects.get(project=project, issue_type__is_epic=True).issue_type
        parent = _item(project, type=epic)
        _item(project, "Task", parent=parent)
        response = copy(parent, type_id=str(epic.id))
        assert response.status_code == status.HTTP_201_CREATED, response.data
        (child,) = _children(response)
        assert not child.type.is_epic


# --- All or nothing ----------------------------------------------------------


class TestRateLimit:
    @pytest.fixture(autouse=True)
    def _two_an_hour(self):
        cache.clear()
        with mock.patch.object(IssueCopyRateThrottle, "rate", "2/hour", create=True):
            yield
        cache.clear()

    def test_a_copy_over_the_limit_is_refused_and_saves_nothing(self, copy, workspace, project, tasks):
        parent, _ = _model(project, 1)
        assert [copy(parent).status_code for _ in range(2)] == [status.HTTP_201_CREATED] * 2
        before = Issue.objects.count()
        tasks.activity.reset_mock()

        refused = copy(parent)

        assert refused.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert int(refused["Retry-After"]) > 0
        assert Issue.objects.count() == before
        tasks.activity.assert_not_called()
        # Each person has their own limit.
        assert copy(parent, user=_member(workspace, project)).status_code == status.HTTP_201_CREATED

    def test_other_requests_neither_spend_the_limit_nor_are_refused_by_it(self, copy, create_user, project):
        parent, _ = _model(project, 1)
        client = _client(create_user)

        def plain(**fields):
            return client.post(_url(project), {"name": "Plain", **fields}, format="json").status_code

        assert {plain(), plain(copy_sub_items_from=None), plain(copy_sub_items_from="")} <= {201, 400}
        assert [plain() for _ in range(3)] == [status.HTTP_201_CREATED] * 3
        assert [copy(parent).status_code for _ in range(3)] == [201, 201, 429]
        assert plain() == status.HTTP_201_CREATED
        assert client.get(_url(project)).status_code == status.HTTP_200_OK


class TestAtomic:
    def test_a_failure_in_the_last_sub_item_leaves_and_queues_nothing(
        self, project, create_user, tasks, django_capture_on_commit_callbacks
    ):
        parent, _ = _model(project)
        before = Issue.all_objects.count()
        create, calls = Issue.objects.create, []

        def fail_on_last(**fields):
            calls.append(fields["name"])
            if fields["name"] == "Step 2":
                raise RuntimeError("storage is gone")
            return create(**fields)

        client = APIClient(raise_request_exception=False)
        client.force_authenticate(user=create_user)
        with (
            mock.patch.object(Issue.objects, "create", side_effect=fail_on_last),
            django_capture_on_commit_callbacks(execute=True) as callbacks,
        ):
            response = client.post(
                _url(project), {"name": "Copy", "copy_sub_items_from": str(parent.id)}, format="json"
            )

        assert response.status_code >= 400
        assert calls == ["Copy", "Step 0", "Step 1", "Step 2"]
        assert Issue.all_objects.count() == before
        assert not callbacks
        for name in TASKS:
            assert not getattr(tasks, name).called

    def test_the_tasks_of_the_sub_items_wait_for_the_commit(self, copy, project, tasks):
        parent, _ = _model(project)

        response = copy(parent, commit=False)

        # Only the parent's own tasks, which its view sends after its transaction.
        ids = {call.kwargs["issue_id"] for call in tasks.version.call_args_list}
        assert ids == {str(response.data["id"])}

    def test_the_limit(self, copy, project):
        parent, _ = _model(project, 100)
        response = copy(parent)
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["sub_issues_count"] == 100
        _item(project, "One too many", parent=parent)
        before = Issue.all_objects.count()
        response = copy(parent)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "A copy can include at most 100 sub-work items."}
        assert Issue.all_objects.count() == before

    def test_the_queries_grow_only_with_the_items(self, copy, workspace, project):
        member = _member(workspace, project)
        label = Label.objects.create(name="hr", project=project, workspace=workspace)

        def queries(count):
            parent, sources = _model(project, count)
            for source in sources:
                _assign(source, member)
                IssueLabel.objects.create(issue=source, label=label, project=project, workspace=workspace)
            with CaptureQueriesContext(connection) as captured:
                assert copy(parent).status_code == status.HTTP_201_CREATED
            return len(captured)

        none, one, thirty = queries(0), queries(1), queries(30)
        assert (thirty - one) / 29 <= 13
        assert one - none <= 30


# --- Side effects -------------------------------------------------------------


class TestAnnouncements:
    def test_each_sub_item_queues_what_creating_it_by_hand_does(self, copy, workspace, project, tasks, create_user):
        parent, sources = _model(project)
        member = _member(workspace, project)
        _assign(sources[1], member)
        Issue.objects.filter(pk=sources[1].pk).update(
            description_html=f'<p><mention-component entity_name="user_mention" entity_identifier="{member.id}">'
            "</mention-component></p>"
        )

        response = copy(parent)

        children = _children(response)
        assert "mention-component" in children[1].description_html
        activity = {call.kwargs["issue_id"]: call.kwargs for call in tasks.activity.call_args_list}
        assert set(activity) == {str(response.data["id"]), *(str(child.id) for child in children)}
        sent = activity[str(children[1].id)]
        assert sent["type"] == "issue.activity.created" and sent["notification"] is True
        assert sent["actor_id"] == str(create_user.id)
        # No description: the people it mentions are not notified again.
        assert json.loads(sent["requested_data"]) == {
            "name": "Step 1",
            "parent_id": str(response.data["id"]),
            "assignee_ids": [str(member.id)],
        }
        for task, key in ((tasks.webhook, "model_id"), (tasks.version, "issue_id")):
            assert {str(child.id) for child in children} <= {call.kwargs[key] for call in task.call_args_list}
        assert not tasks.images.called

    def test_an_assignee_is_recorded_subscribed_and_notified(self, copy, workspace, project, tasks):
        from plane.bgtasks.notification_task import notifications

        parent, (source,) = _model(project, 1)
        member = _member(workspace, project)
        _assign(source, member)
        tasks.activity.side_effect = lambda **task: issue_activity(**task)
        with mock.patch.object(notifications, "delay", side_effect=lambda **task: notifications(**task)):
            (child,) = _children(copy(parent))

        assert IssueSubscriber.objects.filter(issue=child, subscriber=member).exists()
        assert IssueActivity.objects.filter(issue=child, field="assignees", new_identifier=member.id).exists()
        assert Notification.objects.filter(entity_identifier=child.id, receiver=member).exists()

    def test_every_copy_gets_its_own_images_up_to_the_cap(self, copy, project, tasks, create_user):
        def images(count):
            return "".join(f'<image-component src="{uuid4()}"></image-component>' for _ in range(count))

        parent, sources = _model(project, 4)
        for source, count in zip(sources, (30, 0, 25, 15)):
            Issue.objects.filter(pk=source.pk).update(description_html=f"<p>x</p>{images(count)}")

        response = copy(parent, description_html=images(5))

        children = _children(response)
        queued = {call.kwargs["entity_identifier"]: call.kwargs for call in tasks.images.call_args_list}
        # 5 + 30 + 15: the item with 25 does not fit and keeps the source's files.
        assert {key: kwargs["max_copies"] for key, kwargs in queued.items()} == {
            str(response.data["id"]): 5,
            str(children[0].id): 30,
            str(children[3].id): 15,
        }
        assert {kwargs["entity_name"] for kwargs in queued.values()} == {"ISSUE"}
        assert {kwargs["user_id"] for kwargs in queued.values()} == {str(create_user.id)}


# --- Workshops -----------------------------------------------------------------


@pytest.fixture
def workshop(settings, workspace, project, create_user):
    """A Workshop whose sub-work items came from the default checklist, one since renamed."""
    settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
    TrainerProfile.objects.create(workspace=workspace, user=create_user)
    template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name="Standard", is_default=True)
    workshop_type = ensure_project_workshop_type(project)
    parent = _item(project, "NetSec", type=workshop_type)
    _assign(parent, create_user)
    for position, (title, offset) in enumerate((("Prepare", -7), ("Feedback", 1))):
        item = WorkshopChecklistItem.objects.create(
            template=template, position=position, title=title, offset_days=offset
        )
        child = _item(project, "Prepare slides" if position == 0 else title, parent=parent)
        WorkshopChecklistOrigin.objects.create(issue=child, workspace=workspace, item=item, offset_days=offset)
    return SimpleNamespace(
        parent=parent, fields={"type_id": str(workshop_type.id), "assignee_ids": [str(create_user.id)]}
    )


class TestWorkshops:
    def test_the_copied_sub_items_replace_the_default_checklist(self, copy, workshop):
        children = _children(copy(workshop.parent, **workshop.fields))
        assert [child.name for child in children] == ["Prepare slides", "Feedback"]

    def test_applying_the_checklist_again_adds_nothing(self, copy, workshop, create_user):
        from plane.ext.services.workshop_checklist import apply_default_checklist

        copied = Issue.objects.get(pk=copy(workshop.parent, **workshop.fields).data["id"])
        assert apply_default_checklist(copied, actor=create_user)["created"] == []

    @freeze_time("2026-12-01T10:00:00Z", tick=True)
    def test_scheduling_fills_in_the_due_dates(self, copy, workshop, project, create_user):
        copied = copy(workshop.parent, **workshop.fields).data["id"]
        starts_at = datetime(2027, 1, 12, 8, 0, tzinfo=dt_timezone.utc)
        response = _client(create_user).put(
            f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/work-items/{copied}/workshop-schedule/",
            {
                "sessions": [
                    {
                        "starts_at": starts_at.isoformat(),
                        "ends_at": (starts_at + timedelta(hours=4)).isoformat(),
                        "trainer_ids": [str(create_user.id)],
                    }
                ]
            },
            format="json",
        )
        assert response.status_code in (200, 201), response.data
        dates = Issue.objects.filter(parent_id=copied).order_by("created_at").values_list("target_date", flat=True)
        assert list(dates) == [date(2027, 1, 5), date(2027, 1, 13)]

    def test_without_the_key_the_default_checklist_is_added(self, workshop, project, create_user):
        response = _client(create_user).post(_url(project), {"name": "Copy", **workshop.fields}, format="json")
        assert {child.name for child in _children(response)} == {"Prepare", "Feedback"}

    def test_a_workshop_without_sub_items_gets_the_default_checklist(self, copy, workshop):
        Issue.objects.filter(parent=workshop.parent).update(archived_at=timezone.now().date())
        children = _children(copy(workshop.parent, **workshop.fields))
        assert {child.name for child in children} == {"Prepare", "Feedback"}

    def test_the_type_may_change_in_the_form(self, copy, workshop, project):
        task, _ = ensure_project_system_types(project)
        children = _children(copy(workshop.parent, type_id=str(task.id)))
        assert [child.name for child in children] == ["Prepare slides", "Feedback"]
        assert not WorkshopChecklistOrigin.objects.filter(issue__in=children).exists()

    def test_a_task_copied_as_a_workshop_keeps_only_the_copied_sub_items(self, copy, workshop, project):
        parent, _ = _model(project, 2)
        children = _children(copy(parent, **workshop.fields))
        assert [child.name for child in children] == ["Step 0", "Step 1"]

    def test_a_workshop_under_an_epic(self, copy, workshop, workspace, project, create_user):
        """With its trainer it stays a Workshop, without the default checklist; without one it cannot."""
        epic = ProjectIssueType.objects.get(project=project, issue_type__is_epic=True).issue_type
        programme = _item(project, type=epic)
        staffed = _item(project, "Staffed", parent=programme, type=workshop.parent.type)
        _assign(staffed, create_user)
        mixed = _item(project, "Mixed", parent=programme, type=workshop.parent.type)
        _assign(mixed, create_user, _member(workspace, project))
        _item(project, "Unstaffed", parent=programme, type=workshop.parent.type)

        first, second, third = _children(copy(programme, type_id=str(epic.id)))

        assert first.type.system_key == IssueType.SystemKey.WORKSHOP
        assert not Issue.objects.filter(parent=first).exists()
        assert second.type.system_key == third.type.system_key == IssueType.SystemKey.TASK
