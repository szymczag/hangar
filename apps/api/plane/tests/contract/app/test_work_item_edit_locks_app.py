# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Editing a work item locks that work item, not the workspace (FORK.md row 305).

- No edit locks the workspace row; the project row is locked only when the
  request sends a field whose rules compare several work items.
- The work item is locked before it is read, because ``save()`` writes every
  column.
- The background tasks of an edit are published after its commit.
"""

import json
import re
import threading
import time
import uuid
from contextlib import contextmanager
from unittest import mock

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APIClient, APIRequestFactory

from plane.api.serializers import IssueSerializer
from plane.api.views.issue import IssueDetailAPIEndpoint
from plane.app.serializers import IssueCreateSerializer
from plane.db.models import (
    Intake,
    IntakeIssue,
    Issue,
    IssueAssignee,
    IssueComment,
    Project,
    ProjectMember,
    State,
)
from plane.ext.models import TrainerProfile
from plane.ext.services import (
    APP_PROJECT_LOCK_KEYS,
    PUBLIC_PROJECT_LOCK_KEYS,
    ensure_project_system_types,
    lock_work_item_edit,
)
from plane.ext.services.issue_types import enable_workshops, workshop_count, workshops_enabled
from plane.ext.views.project_workshops import ProjectWorkshopsEndpoint

APP = "plane.app.views.issue.base"
PUBLIC = "plane.api.views.issue"
APP_INTAKE = "plane.app.views.intake.base"
PUBLIC_INTAKE = "plane.api.views.intake"

LOCK = re.compile(r'FOR (?:NO KEY )?UPDATE(?: OF "(\w+)")?')


def _project(workspace, owner, identifier="LCK"):
    project = Project.objects.create(
        name=f"Locks {identifier}", identifier=identifier, workspace=workspace, created_by=owner, intake_view=True
    )
    ProjectMember.objects.create(project=project, member=owner, workspace=workspace, role=20)
    State.objects.create(name="Backlog", project=project, workspace=workspace, group="backlog", default=True)
    ensure_project_system_types(project)
    return project


def _issue(project, name="Item", **extra):
    extra.setdefault("type", ensure_project_system_types(project)[0])
    return Issue.objects.create(name=name, project=project, workspace=project.workspace, **extra)


def _app_url(issue):
    return f"/api/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}/"


def _public_url(issue):
    return f"/api/v1/workspaces/{issue.workspace.slug}/projects/{issue.project_id}/work-items/{issue.id}/"


def _app_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def project(workspace, create_user):
    return _project(workspace, create_user)


@pytest.fixture
def app_client(create_user):
    return _app_client(create_user)


@pytest.fixture
def public_client(api_token):
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=api_token.token)
    return client


@pytest.fixture
def intake_issue(project, workspace, create_user):
    State.objects.create(name="Triage", group="triage", project=project, workspace=workspace)
    intake = Intake.objects.create(name="Intake", project=project, workspace=workspace, is_default=True)
    issue = _issue(project, "Intake item", created_by=create_user)
    IntakeIssue.objects.create(intake=intake, issue=issue, project=project, workspace=workspace)
    return issue


@pytest.fixture
def tasks():
    """The names of the published tasks, in order, with their arguments."""
    published = []

    def record(name):
        return lambda **kwargs: published.append((name, kwargs))

    targets = [
        (module, name)
        for module, names in {
            APP: ("issue_activity", "model_activity", "issue_description_version_task"),
            PUBLIC: ("issue_activity", "model_activity"),
            APP_INTAKE: ("issue_activity", "issue_description_version_task"),
            PUBLIC_INTAKE: ("issue_activity",),
        }.items()
        for name in names
    ]
    patches = [mock.patch(f"{module}.{name}", **{"delay.side_effect": record(name)}) for module, name in targets]
    for patch in patches:
        patch.start()
    yield published
    for patch in patches:
        patch.stop()


def _locked_tables(queries):
    """The tables whose rows the queries lock, in order.

    A lock without ``OF`` covers every joined table, so all of them count.
    """
    tables = []
    for query in queries.captured_queries:
        match = LOCK.search(query["sql"])
        if match is None:
            continue
        tables += [match.group(1)] if match.group(1) else re.findall(r'(?:FROM|JOIN) "(\w+)"', query["sql"])
    return tables


def _values(project):
    parent = _issue(project, "Parent")
    task_type, _ = ensure_project_system_types(project)
    return {
        "parent_id": str(parent.id),
        "parent": str(parent.id),
        "type_id": str(task_type.id),
        "type": str(task_type.id),
        "external_id": "ext-1",
        "external_source": "sync",
        "name": "Renamed",
        "priority": "high",
        "description_html": "<p>text</p>",
        "assignee_ids": [],
        "label_ids": [],
        "assignees": [],
        "labels": [],
        "state_id": str(State.objects.get(project=project, default=True).id),
        "target_date": "2030-01-01",
    }


@pytest.mark.contract
@pytest.mark.django_db
class TestLockedRows:
    @pytest.mark.parametrize("key", ["parent_id", "type_id"])
    @pytest.mark.parametrize("method", ["patch", "put"])
    def test_app_edit_locks_the_project_for_the_listed_keys(self, app_client, project, tasks, method, key):
        issue = _issue(project)
        body = {"name": "Item", key: _values(project)[key]}

        with CaptureQueriesContext(connection) as queries:
            response = getattr(app_client, method)(_app_url(issue), body, format="json")

        assert status.is_success(response.status_code), response.data
        assert _locked_tables(queries) == ["projects", "issues"]

    @pytest.mark.parametrize(
        "key",
        ["name", "priority", "description_html", "assignee_ids", "label_ids", "state_id", "target_date", "parent"],
    )
    @pytest.mark.parametrize("method", ["patch", "put"])
    def test_app_edit_locks_only_the_work_item_otherwise(self, app_client, project, tasks, method, key):
        """``parent`` is here because the app serializer ignores that spelling."""
        issue = _issue(project)
        body = {"name": "Item", key: _values(project)[key]}

        with CaptureQueriesContext(connection) as queries:
            response = getattr(app_client, method)(_app_url(issue), body, format="json")

        assert status.is_success(response.status_code), response.data
        assert _locked_tables(queries) == ["issues"]

    @pytest.mark.parametrize("key", sorted(PUBLIC_PROJECT_LOCK_KEYS))
    @pytest.mark.parametrize("format", ["json", "multipart"])
    def test_public_edit_locks_the_project_for_the_listed_keys(self, public_client, project, tasks, key, format):
        issue, body = _issue(project), {key: _values(project)[key]}

        with CaptureQueriesContext(connection) as queries:
            response = public_client.patch(_public_url(issue), body, format=format)

        assert response.status_code == status.HTTP_200_OK, response.data
        assert _locked_tables(queries) == ["projects", "issues"]

    @pytest.mark.parametrize("key", ["name", "priority", "assignees", "labels", "state_id", "target_date"])
    def test_public_edit_locks_only_the_work_item_otherwise(self, public_client, project, tasks, key):
        issue, body = _issue(project), {key: _values(project)[key]}

        with CaptureQueriesContext(connection) as queries:
            response = public_client.patch(_public_url(issue), body, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data
        assert _locked_tables(queries) == ["issues"]

    def test_clearing_the_parent_locks_the_project(self, app_client, public_client, project, tasks):
        """The key decides, not its value."""
        for client, url, key in (
            (app_client, _app_url, "parent_id"),
            (public_client, _public_url, "parent_id"),
            (public_client, _public_url, "parent"),
        ):
            issue = _issue(project, parent=_issue(project, "Parent"))
            with CaptureQueriesContext(connection) as queries:
                response = client.patch(url(issue), {key: None}, format="json")
            assert status.is_success(response.status_code), response.data
            assert _locked_tables(queries) == ["projects", "issues"]
            issue.refresh_from_db()
            assert issue.parent_id is None

    def test_intake_edits_lock_the_project_and_the_work_item(
        self, app_client, public_client, project, intake_issue, tasks
    ):
        base = f"workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{intake_issue.id}/"
        for client, url in ((app_client, f"/api/{base}"), (public_client, f"/api/v1/{base}")):
            with CaptureQueriesContext(connection) as queries:
                response = client.patch(url, {"issue": {"name": "Renamed"}}, format="json")
            assert response.status_code == status.HTTP_200_OK, response.data
            assert _locked_tables(queries) == ["projects", "issues"]

    def test_attaching_sub_work_items_does_not_lock_the_workspace(self, app_client, project):
        parent, child = _issue(project, "Parent"), _issue(project, "Child")

        with CaptureQueriesContext(connection) as queries:
            response = app_client.post(
                f"{_app_url(parent)}sub-issues/", {"sub_issue_ids": [str(child.id)]}, format="json"
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert _locked_tables(queries) == ["projects", "issues", "issues"]

    def test_the_unrouted_upsert_does_not_lock_the_workspace(self, api_token, project, tasks):
        _issue(project, external_id="ext-1", external_source="sync")
        request = APIRequestFactory().put(
            "/",
            {"name": "Renamed", "external_id": "ext-1", "external_source": "sync"},
            format="json",
            HTTP_X_API_KEY=api_token.token,
        )

        with CaptureQueriesContext(connection) as queries:
            response = IssueDetailAPIEndpoint.as_view(http_method_names=["put"])(
                request, slug=project.workspace.slug, project_id=project.id
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert _locked_tables(queries) == ["projects", "issues"]

    def test_the_workshops_switch_does_not_lock_the_workspace(self, settings, app_client, project):
        settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
        enable_workshops(project)

        with (
            mock.patch.object(ProjectWorkshopsEndpoint, "authentication_classes", []),
            CaptureQueriesContext(connection) as queries,
        ):
            response = app_client.put(
                f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/capacity/workshops/",
                {"enabled": False},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert _locked_tables(queries) == ["projects"]

    def test_the_work_item_is_locked_before_it_is_read(self, app_client, public_client, project, intake_issue, tasks):
        intake = f"workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{intake_issue.id}/"
        for client, method, url, body in (
            (app_client, "patch", _app_url(_issue(project)), {"name": "Renamed"}),
            (app_client, "put", _app_url(_issue(project)), {"name": "Renamed"}),
            (public_client, "patch", _public_url(_issue(project)), {"name": "Renamed"}),
            (app_client, "patch", f"/api/{intake}", {"issue": {"name": "Renamed"}}),
            (public_client, "patch", f"/api/v1/{intake}", {"issue": {"name": "Renamed"}}),
        ):
            with CaptureQueriesContext(connection) as queries:
                response = getattr(client, method)(url, body, format="json")
            assert status.is_success(response.status_code), response.data
            sql = [query["sql"] for query in queries.captured_queries]
            lock = next(i for i, q in enumerate(sql) if 'FOR NO KEY UPDATE OF "issues"' in q)
            # The first query that loads the columns save() writes back.
            read = next(i for i, q in enumerate(sql) if q.startswith("SELECT") and '"issues"."sort_order"' in q)
            assert lock < read


@pytest.mark.contract
class TestLockKeysMatchTheSerializers:
    """A new writable spelling of these fields has to join the lock keys."""

    @pytest.mark.parametrize(
        "serializer, columns, keys",
        [
            (IssueCreateSerializer, {"parent", "type"}, APP_PROJECT_LOCK_KEYS),
            (IssueSerializer, {"parent", "type", "external_id", "external_source"}, PUBLIC_PROJECT_LOCK_KEYS),
        ],
    )
    def test_every_writable_spelling_is_listed(self, serializer, columns, keys):
        writable = {
            name
            for name, field in serializer(instance=Issue()).fields.items()
            if not field.read_only and (field.source or name) in columns
        }

        assert writable
        assert writable <= keys

    def test_every_public_alias_of_a_listed_field_is_listed(self):
        from plane.api.serializers.issue import ISSUE_FIELD_ALIASES

        assert {alias for alias, field in ISSUE_FIELD_ALIASES.items() if field in PUBLIC_PROJECT_LOCK_KEYS} == {
            "parent",
            "type",
        }


@pytest.mark.contract
@pytest.mark.django_db
class TestAnswersStayTheSame:
    def test_missing_rows_are_404(self, app_client, public_client, project, workspace, create_user):
        missing, deleted = Issue(id=uuid.uuid4(), workspace=workspace, project=project), _issue(project)
        Issue.objects.filter(pk=deleted.pk).delete()
        other = _issue(_project(workspace, create_user, "OTH"))
        elsewhere = Issue(id=other.id, workspace=workspace, project=project)

        for issue in (missing, deleted, elsewhere):
            for body in ({"name": "Renamed"}, {"parent_id": None}):
                for method in ("patch", "put"):
                    response = getattr(app_client, method)(_app_url(issue), body, format="json")
                    assert response.status_code == status.HTTP_404_NOT_FOUND
                    assert response.data == {"error": "Issue not found"}
                response = public_client.patch(_public_url(issue), body, format="json")
                assert response.status_code == status.HTTP_404_NOT_FOUND
                assert response.data == {"error": "The requested resource does not exist."}
        other.refresh_from_db()
        assert other.name == "Item"

    def test_a_json_array_is_refused_without_a_project_lock(self, public_client, project):
        issue = _issue(project)

        with CaptureQueriesContext(connection) as queries:
            response = public_client.patch(_public_url(issue), ["parent_id"], format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "non_field_errors" in response.data
        assert _locked_tables(queries) == ["issues"]


@pytest.mark.contract
@pytest.mark.django_db
class TestPublishAfterCommit:
    def _capture(self, capture, tasks, send, expected):
        with capture() as callbacks:
            response = send()
        assert status.is_success(response.status_code), response.data
        assert tasks == []
        for callback in callbacks:
            callback()
        assert [name for name, _ in tasks] == expected
        return [kwargs for _, kwargs in tasks]

    def test_app_edit(self, app_client, project, tasks, django_capture_on_commit_callbacks):
        issue = _issue(project)
        # The description version task is queued only for an edit of the description.
        body = {"name": "Renamed", "description_html": "<p>New</p>"}

        sent = self._capture(
            django_capture_on_commit_callbacks,
            tasks,
            lambda: app_client.patch(_app_url(issue), body, format="json"),
            ["issue_activity", "model_activity", "issue_description_version_task"],
        )

        assert json.loads(sent[0]["requested_data"]) == body
        assert json.loads(sent[0]["current_instance"])["name"] == "Item"
        assert sent[1]["requested_data"] == body
        assert json.loads(sent[2]["updated_issue"])["description_html"] == "<p></p>"

    def test_public_edit(self, public_client, project, tasks, django_capture_on_commit_callbacks):
        issue = _issue(project)

        sent = self._capture(
            django_capture_on_commit_callbacks,
            tasks,
            lambda: public_client.patch(_public_url(issue), {"name": "Renamed"}, format="json"),
            ["issue_activity", "model_activity"],
        )

        assert json.loads(sent[0]["requested_data"]) == {"name": "Renamed"}
        assert json.loads(sent[0]["current_instance"])["name"] == "Item"
        assert json.loads(sent[1]["current_instance"])["name"] == "Item"

    @pytest.mark.parametrize(
        "prefix, expected",
        [
            ("/api", ["issue_activity", "issue_description_version_task", "issue_activity"]),
            ("/api/v1", ["issue_activity", "issue_activity"]),
        ],
    )
    def test_intake_edit_reports_the_values_from_before_the_save(
        self,
        app_client,
        public_client,
        project,
        intake_issue,
        tasks,
        django_capture_on_commit_callbacks,
        prefix,
        expected,
    ):
        client = app_client if prefix == "/api" else public_client
        url = f"{prefix}/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{intake_issue.id}/"

        sent = self._capture(
            django_capture_on_commit_callbacks,
            tasks,
            lambda: client.patch(url, {"issue": {"name": "Renamed"}, "status": -1}, format="json"),
            expected,
        )

        assert sent[0]["type"] == "issue.activity.updated"
        assert json.loads(sent[0]["current_instance"])["name"] == "Intake item"
        assert sent[-1]["type"] == "intake.activity.created"
        assert json.loads(sent[-1]["current_instance"])["status"] == -2
        assert json.loads(sent[-1]["requested_data"]) == {"status": -1}

    def test_an_edit_that_rolls_back_publishes_nothing(
        self, public_client, project, intake_issue, tasks, django_capture_on_commit_callbacks
    ):
        """The public intake edit used to publish before it saved."""
        url = f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{intake_issue.id}/"

        with (
            mock.patch.object(Issue, "save", side_effect=RuntimeError("no save")),
            django_capture_on_commit_callbacks(execute=True) as callbacks,
        ):
            response = public_client.patch(url, {"issue": {"name": "Renamed"}}, format="json")

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert callbacks == []
        assert tasks == []


class _Paused:
    """One request held inside its transaction, after its writes and before its commit."""

    def __init__(self):
        self.reached, self.release = threading.Event(), threading.Event()
        self.thread = None


def _run(send, results, name):
    try:
        results[name] = send()
    except Exception as exc:  # reported by the assertion on the result
        results[name] = exc
    finally:
        connection.close()


def _waits_for_a_lock():
    with connection.cursor() as cursor:
        # Inside a transaction PostgreSQL keeps answering from its first read of the view.
        cursor.execute("SELECT pg_stat_clear_snapshot()")
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
        )
        return cursor.fetchone()[0] > 0


@contextmanager
def _held(target, send, results):
    """Send a request and keep it at its call of ``target``, which follows its save."""
    held = _Paused()
    original = mock.DEFAULT

    def pause(*args, **kwargs):
        if threading.current_thread() is held.thread:
            held.reached.set()
            assert held.release.wait(timeout=30)
        return original(*args, **kwargs)

    module, name = target.rsplit(".", 1)
    original = getattr(__import__(module, fromlist=[name]), name)
    held.thread = threading.Thread(target=_run, args=(send, results, "first"))
    with mock.patch(target, side_effect=pause):
        held.thread.start()
        try:
            assert held.reached.wait(timeout=30), results
            yield held
        finally:
            held.release.set()
            held.thread.join(timeout=30)


def _race(target, first, second):
    """Send ``second`` while ``first`` has saved but not committed.

    ``first`` commits once ``second`` has answered or waits for a lock, so the
    outcome does not depend on timing.
    """
    results = {}
    with _held(target, first, results) as held:
        other = threading.Thread(target=_run, args=(second, results, "second"))
        other.start()
        deadline = time.monotonic() + 30
        while other.is_alive() and not _waits_for_a_lock() and time.monotonic() < deadline:
            time.sleep(0.01)
        held.release.set()
        other.join(timeout=30)
        assert not other.is_alive()
    codes = [getattr(results.get(name), "status_code", results.get(name)) for name in ("first", "second")]
    return codes, results


@pytest.mark.contract
@pytest.mark.django_db(transaction=True)
class TestConcurrentEdits:
    @pytest.mark.parametrize("second_api", ["app", "public"])
    def test_two_parent_changes_cannot_form_a_cycle(self, create_user, public_client, project, tasks, second_api):
        a, b = _issue(project, "A"), _issue(project, "B")
        client, url = (_app_client(create_user), _app_url) if second_api == "app" else (public_client, _public_url)

        codes, _ = _race(
            f"{APP}.writable_data",
            lambda: _app_client(create_user).patch(_app_url(a), {"parent_id": str(b.id)}, format="json"),
            lambda: client.patch(url(b), {"parent_id": str(a.id)}, format="json"),
        )

        assert codes == [204, 400]
        a.refresh_from_db()
        b.refresh_from_db()
        assert (a.parent_id, b.parent_id) == (b.id, None)

    @pytest.mark.parametrize("second_api", ["app", "public"])
    def test_two_edits_of_one_work_item_keep_both_changes(self, create_user, public_client, project, tasks, second_api):
        issue = _issue(project)
        client, url = (_app_client(create_user), _app_url) if second_api == "app" else (public_client, _public_url)

        codes, _ = _race(
            f"{APP}.writable_data",
            lambda: _app_client(create_user).patch(_app_url(issue), {"name": "Renamed"}, format="json"),
            lambda: client.patch(url(issue), {"priority": "urgent"}, format="json"),
        )

        assert codes == [204, 204 if second_api == "app" else 200]
        issue.refresh_from_db()
        assert (issue.name, issue.priority) == ("Renamed", "urgent")

    @pytest.mark.parametrize("second_api", ["app", "public"])
    def test_an_intake_edit_keeps_a_concurrent_change(
        self, create_user, public_client, project, intake_issue, tasks, second_api
    ):
        """An ordinary edit holds no project lock, so intake needs the row lock too."""
        client = _app_client(create_user) if second_api == "app" else public_client
        prefix = "/api" if second_api == "app" else "/api/v1"
        url = f"{prefix}/workspaces/{project.workspace.slug}/projects/{project.id}/intake-issues/{intake_issue.id}/"

        codes, _ = _race(
            f"{APP}.writable_data",
            lambda: _app_client(create_user).patch(_app_url(intake_issue), {"name": "Renamed"}, format="json"),
            lambda: client.patch(url, {"issue": {"priority": "urgent"}}, format="json"),
        )

        assert codes == [204, 200]
        intake_issue.refresh_from_db()
        assert (intake_issue.name, intake_issue.priority) == ("Renamed", "urgent")

    def test_two_edits_cannot_take_one_external_id(self, public_client, project, tasks):
        a, b = _issue(project, "A"), _issue(project, "B")
        body = {"external_id": "ext-1", "external_source": "sync"}

        codes, _ = _race(
            f"{PUBLIC}.writable_data",
            lambda: public_client.patch(_public_url(a), body, format="json"),
            lambda: public_client.patch(_public_url(b), body, format="json"),
        )

        assert codes == [200, 409]
        assert list(Issue.objects.filter(external_id="ext-1").values_list("id", flat=True)) == [a.id]

    def test_a_work_item_cannot_become_a_workshop_while_workshops_are_turned_off(
        self, settings, create_user, project, tasks
    ):
        settings.GOOGLE_CALENDAR_CAPACITY_ENABLED = True
        TrainerProfile.objects.create(
            workspace=project.workspace, user=create_user, status=TrainerProfile.Status.ACTIVE
        )
        workshop = enable_workshops(project)
        issue = _issue(project)
        IssueAssignee.objects.create(issue=issue, assignee=create_user, project=project, workspace=project.workspace)
        switch = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/capacity/workshops/"

        with mock.patch.object(ProjectWorkshopsEndpoint, "authentication_classes", []):
            codes, results = _race(
                f"{APP}.writable_data",
                lambda: _app_client(create_user).patch(_app_url(issue), {"type_id": str(workshop.id)}, format="json"),
                lambda: _app_client(create_user).put(switch, {"enabled": False}, format="json"),
            )

        assert codes == [204, 409]
        assert results["second"].data["code"] == "workshops_in_use"
        assert workshop_count(project) == 1 and workshops_enabled(project)

    def test_a_held_edit_delays_nobody_else(self, create_user, project, tasks):
        """Other projects, and other work items of the same project, go on."""
        held_issue, neighbour = _issue(project), _issue(project, "Neighbour")
        elsewhere = _issue(_project(project.workspace, create_user, "OTH"))
        results = {}

        with _held(
            f"{APP}.writable_data",
            lambda: _app_client(create_user).patch(_app_url(held_issue), {"name": "Renamed"}, format="json"),
            results,
        ):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = '2s'")
                for issue in (elsewhere, neighbour, held_issue):
                    IssueComment.objects.create(
                        issue=issue, project=issue.project, workspace=issue.workspace, comment_html="<p>x</p>"
                    )
                response = _app_client(create_user).patch(_app_url(neighbour), {"name": "Edited"}, format="json")
                assert response.status_code == status.HTTP_204_NO_CONTENT
                assert "first" not in results

        assert results["first"].status_code == status.HTTP_204_NO_CONTENT

    def test_an_edit_does_not_deadlock_with_type_provisioning(self, create_user, project):
        """Provisioning holds the workspace and waits for untyped work items; the
        edit of one holds it and inserts rows that reference the workspace."""
        issue = _issue(project)
        Issue.objects.filter(pk=issue.pk).update(type=None)
        results, locked = {}, threading.Event()

        def edit():
            with transaction.atomic():
                lock_work_item_edit(
                    slug=project.workspace.slug, project_id=project.id, issue_id=issue.id, lock_project=False
                )
                locked.set()
                deadline = time.monotonic() + 30
                while not _waits_for_a_lock() and time.monotonic() < deadline:
                    time.sleep(0.01)
                IssueAssignee.objects.create(
                    issue=issue, assignee=create_user, project=project, workspace=project.workspace
                )
            return "ok"

        def provision():
            assert locked.wait(timeout=30)
            ensure_project_system_types(project)
            return "ok"

        threads = [
            threading.Thread(target=_run, args=(send, results, name))
            for name, send in (("edit", edit), ("provision", provision))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        assert results == {"edit": "ok", "provision": "ok"}
        issue.refresh_from_db()
        assert issue.type_id is not None

    def test_with_the_broker_down_the_edit_is_stored_and_the_answer_is_500(self, create_user, project):
        issue = _issue(project)

        with mock.patch(f"{APP}.issue_activity") as issue_activity:
            issue_activity.delay.side_effect = ConnectionError("no broker")
            response = _app_client(create_user).patch(_app_url(issue), {"name": "Renamed"}, format="json")

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        issue.refresh_from_db()
        assert issue.name == "Renamed"
