# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Clearing a property of a work item leaves an entry in its history, like setting it does (#764)."""

import json
from unittest import mock

import pytest

from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import (
    Cycle,
    Estimate,
    EstimatePoint,
    Issue,
    IssueActivity,
    IssueType,
    Label,
    Module,
    Project,
    ProjectMember,
    State,
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def raise_task_errors():
    # The task logs and swallows errors
    def reraise(error, *args, **kwargs):
        raise error

    with mock.patch("plane.bgtasks.issue_activities_task.log_exception", side_effect=reraise):
        yield


@pytest.fixture
def issue(db, workspace, create_user):
    project = Project.objects.create(name="Home", identifier="HOME", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return Issue.objects.create(name="Item", project=project, workspace=workspace)


@pytest.fixture
def run(issue, create_user):
    def run(requested_data, current_instance, type="issue.activity.updated"):
        issue_activity(
            type=type,
            requested_data=json.dumps(requested_data),
            current_instance=json.dumps(current_instance),
            issue_id=str(issue.id),
            actor_id=str(create_user.id),
            project_id=str(issue.project_id),
            epoch=1,
        )
        return IssueActivity.objects.filter(issue=issue)

    return run


def entry(activity):
    return (
        activity.verb,
        activity.old_value,
        activity.new_value,
        str(activity.old_identifier) if activity.old_identifier else None,
        str(activity.new_identifier) if activity.new_identifier else None,
    )


@pytest.fixture
def points(issue):
    """Two values of an estimate, of the type asked for."""

    def points(type, *values):
        scope = {"project": issue.project, "workspace": issue.workspace}
        estimate = Estimate.objects.create(name="Estimate", type=type, **scope)
        return [EstimatePoint.objects.create(estimate=estimate, value=value, **scope) for value in values]

    return points


@pytest.mark.parametrize("type,values", [("points", "35"), ("categories", "SM"), ("time", ("60", "90"))])
def test_an_estimate_set_changed_and_cleared(run, points, type, values):
    first, second = points(type, *values)
    a, b = str(first.id), str(second.id)

    assert entry(run({"estimate_point": a}, {"estimate_point": None}).get()) == ("updated", None, first.value, None, a)
    IssueActivity.objects.all().delete()
    assert entry(run({"estimate_point": b}, {"estimate_point": a}).get()) == (
        "updated",
        first.value,
        second.value,
        a,
        b,
    )
    IssueActivity.objects.all().delete()
    cleared = run({"estimate_point": None}, {"estimate_point": b}).get()
    assert entry(cleared) == ("removed", second.value, None, b, None)
    assert cleared.field == f"estimate_{type}"


@pytest.mark.parametrize("estimate_first", [True, False])
def test_an_estimate_cleared_with_another_property(run, points, estimate_first):
    (point,) = points("points", "3")
    requested = {"estimate_point": None, "priority": "high"}
    if not estimate_first:
        requested = dict(reversed(requested.items()))
    activities = run(requested, {"estimate_point": str(point.id), "priority": "none"})

    assert set(activities.values_list("field", "old_value", "new_value")) == {
        ("estimate_points", "3", None),
        ("priority", "none", "high"),
    }


def test_a_cleared_estimate_value_deleted_meanwhile(run, points):
    # Deleting a value clears it from its work items, and this task may run after the value is gone.
    (point,) = points("categories", "S")
    EstimatePoint.objects.filter(pk=point.pk).delete()
    cleared = run({"estimate_point": None}, {"estimate_point": str(point.id)}).get()

    assert cleared.field == "estimate_categories"
    assert entry(cleared) == ("removed", "S", None, str(point.id), None)


def test_a_replaced_estimate_value_deleted_meanwhile(run, points):
    old, new = points("points", "3", "5")
    EstimatePoint.objects.filter(pk=old.pk).delete()
    changed = run({"estimate_point": str(new.id)}, {"estimate_point": str(old.id)}).get()

    assert entry(changed) == ("updated", "3", "5", str(old.id), str(new.id))


def test_a_cleared_estimate_value_that_no_longer_exists(run, points):
    (point,) = points("points", "3")
    EstimatePoint.all_objects.filter(pk=point.pk).delete()
    cleared = run({"estimate_point": None}, {"estimate_point": str(point.id)}).get()

    # The field name of entries older than the estimate types
    assert cleared.field == "estimate_point"
    assert entry(cleared) == ("removed", None, None, str(point.id), None)


@pytest.mark.parametrize("key", ["parent_id", "parent", "state_id", "state", "type_id", "label_ids", "assignee_ids"])
def test_another_cleared_reference(run, issue, create_user, key):
    scope = {"project": issue.project, "workspace": issue.workspace}
    name = key.removesuffix("_id").removesuffix("_ids")
    if name == "parent":
        old = Issue.objects.create(name="Parent", **scope)
        value = f"HOME-{old.sequence_id}"
    elif name == "state":
        old = State.objects.create(name="Todo", group="unstarted", **scope)
        value = old.name
    elif name == "type":
        old = IssueType.objects.create(name="Kind", workspace=issue.workspace)
        value = old.name
    elif name == "label":
        old = Label.objects.create(name="Label", **scope)
        value = old.name
    else:
        old, value = create_user, create_user.display_name
    many = key.endswith("_ids")
    cleared = run({key: [] if many else None}, {key: [str(old.id)] if many else str(old.id)}).get()

    assert (cleared.old_value, cleared.new_value or None) == (value, None)
    assert (cleared.old_identifier, cleared.new_identifier) == (old.id, None)


@pytest.mark.parametrize("key", ["start_date", "target_date"])
def test_a_cleared_date(run, key):
    cleared = run({key: None}, {key: "2027-01-02"}).get()
    assert (cleared.field, cleared.old_value, cleared.new_value) == (key, "2027-01-02", "")


def test_a_cleared_cycle_and_module(run, issue, create_user):
    scope = {"project": issue.project, "workspace": issue.workspace}
    cycle = Cycle.objects.create(name="Cycle", owned_by=create_user, **scope)
    module = Module.objects.create(name="Module", **scope)
    run({"cycle_id": str(cycle.id), "issues": [str(issue.id)]}, {}, type="cycle.activity.deleted")
    activities = run({"module_id": str(module.id)}, {"module_name": "Module"}, type="module.activity.deleted")

    assert set(activities.values_list("field", "verb", "old_value", "new_value")) == {
        ("cycles", "deleted", "Cycle", ""),
        ("modules", "deleted", "Module", ""),
    }
