# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Lists grouped by module, label or assignee keep a work item that lost its last one (#842).

Removing a module, label or assignee keeps its row and sets ``deleted_at``. Such a row must
neither hide the work item nor put it into the group it was removed from.
"""

from collections import Counter

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    Cycle,
    CycleIssue,
    DeployBoard,
    Issue,
    IssueAssignee,
    IssueLabel,
    Label,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.ext.services import ensure_project_system_types

# What happened to the relations of a work item, in order, and the groups it is left in
HISTORIES = {
    "never": ([], ""),
    "removed": (["+a", "-a"], ""),
    "removed twice": (["+a", "-a", "+a", "-a"], ""),
    "both removed": (["+a", "+b", "-a", "-b"], ""),
    "moved": (["+a", "-a", "+b"], "b"),
    "one of two removed": (["+a", "+b", "-b"], "a"),
    "added again": (["+a", "-a", "+a"], "a"),
    "in one": (["+a"], "a"),
    "in two": (["+a", "+b"], "ab"),
}
FIELDS = {"module": "issue_module__module_id", "label": "labels__id", "assignee": "assignees__id"}
IDS = {"module": "module_ids", "label": "label_ids", "assignee": "assignee_ids"}
FILTERS = {"module": "module", "label": "labels", "assignee": "assignees"}

PROJECT = "/api/workspaces/{slug}/projects/{project}"
SURFACES = {
    "project": f"{PROJECT}/issues/",
    "cycle": f"{PROJECT}/cycles/{{cycle}}/cycle-issues/",
    "module": f"{PROJECT}/modules/{{module}}/issues/",
    "archived": f"{PROJECT}/archived-issues/",
    "epics": f"{PROJECT}/epics/",
    "profile": "/api/workspaces/{slug}/user-issues/{user}/",
    "published": "/api/public/anchor/{anchor}/issues/",
}
PRIVATE_SURFACES = [surface for surface in SURFACES if surface != "published"]


def relations_of(surface):
    # A published board does not group by people
    return ["module", "label"] if surface == "published" else list(FIELDS)


CASES = [(surface, relation) for surface in SURFACES for relation in relations_of(surface)]
PAIRS = [
    (surface, group, sub_group)
    for surface in SURFACES
    for group in relations_of(surface)
    for sub_group in relations_of(surface)
    if group != sub_group
]


class Board:
    """One work item for each history. Each relation of an item follows another history."""

    def __init__(self, workspace, user, client):
        self.workspace, self.user, self.client = workspace, user, client
        self.project = Project.objects.create(name="Board", identifier="BRD", workspace=workspace, created_by=user)
        self.scope = scope = {"project": self.project, "workspace": workspace}
        ProjectMember.objects.create(member=user, role=20, **scope)
        State.objects.create(name="Todo", group="unstarted", default=True, **scope)
        people = [User.objects.create(email=f"{name}@example.com", username=name) for name in "ab"]
        for person in people:
            WorkspaceMember.objects.create(workspace=workspace, member=person, role=15)
            ProjectMember.objects.create(member=person, role=15, **scope)
        self.values = {
            "module": {name: Module.objects.create(name=name, **scope) for name in "ab"},
            "label": {name: Label.objects.create(name=name, **scope) for name in "ab"},
            "assignee": dict(zip("ab", people)),
        }
        through = {"module": ModuleIssue, "label": IssueLabel, "assignee": IssueAssignee}
        self.cycle = Cycle.objects.create(name="all", owned_by=user, **scope)
        self.module = Module.objects.create(name="all", **scope)
        self.surface = None

        names = list(HISTORIES)
        self.groups = {relation: {} for relation in FIELDS}
        self.items = {}
        for number, name in enumerate(names):
            item = Issue(name=name, **scope)
            item.save(created_by_id=user.id)
            self.items[name] = item
            CycleIssue.objects.create(issue=item, cycle=self.cycle, **scope)
            for shift, relation in enumerate(FIELDS):
                steps, left = HISTORIES[names[(number + shift) % len(names)]]
                for sign, value in steps:
                    row = {"issue": item, relation: self.values[relation][value]}
                    if sign == "+":
                        through[relation].objects.create(**row, **scope)
                    else:
                        through[relation].objects.get(**row).delete()
                self.groups[relation][name] = {str(self.values[relation][value].id) for value in left} or {"None"}

    def open(self, surface):
        """Put the work items on the list of this surface."""
        self.surface = surface
        items = Issue.objects.filter(project=self.project)
        if surface == "archived":
            items.update(archived_at=timezone.now())
        if surface == "epics":
            items.update(type=ensure_project_system_types(self.project)[1])
        if surface == "module":
            # Then every item is in at least this module
            for name, item in self.items.items():
                ModuleIssue.objects.create(issue=item, module=self.module, **self.scope)
                self.groups["module"][name] = (self.groups["module"][name] - {"None"}) | {str(self.module.id)}
        if surface == "published":
            self.client = APIClient()
        anchor = DeployBoard.objects.create(
            entity_name="project", entity_identifier=self.project.id, **self.scope
        ).anchor
        self.url = SURFACES[surface].format(
            slug=self.workspace.slug,
            project=self.project.id,
            cycle=self.cycle.id,
            module=self.module.id,
            user=self.user.id,
            anchor=anchor,
        )
        return self

    def get(self, **params):
        response = self.client.get(self.url, params)
        assert response.status_code == 200, response.data
        return response.data

    def expected(self, *relations):
        """How often each item must be listed in each group, or pair of groups."""
        shown = {}
        for name in self.items:
            keys = [()]
            for relation in relations:
                keys = [(*key, group) for key in keys for group in self.groups[relation][name]]
            shown.update({(*key, name): 1 for key in keys})
        return shown


@pytest.fixture
def board(db, workspace, create_user, session_client):
    cache.clear()
    yield Board(workspace, create_user, session_client)
    cache.clear()


def listed(results, depth):
    """(group, ..., name) of every listed row."""
    if not depth:
        return [(row["name"],) for row in results]
    return [(group, *rest) for group, body in results.items() for rest in listed(body["results"], depth - 1)]


def totals(shown, depth):
    """How many items there are in each group, for the counts."""
    return Counter(key[:depth] for key in {(*key[:depth], key[-1]) for key in shown})


@pytest.mark.contract
class TestGrouped:
    @pytest.mark.parametrize("surface, relation", CASES)
    def test_group(self, board, surface, relation):
        body = board.open(surface).get(group_by=FIELDS[relation])

        expected = board.expected(relation)
        assert Counter(listed(body["results"], 1)) == expected
        assert {(group,): content["total_results"] for group, content in body["results"].items()} == totals(expected, 1)
        assert body["total_count"] == len(HISTORIES)

    @pytest.mark.parametrize("surface, relation", CASES)
    def test_sub_group(self, board, surface, relation):
        body = board.open(surface).get(group_by="priority", sub_group_by=FIELDS[relation])

        expected = board.expected(relation)
        assert Counter(key[1:] for key in listed(body["results"], 2)) == expected
        (group,) = [content for content in body["results"].values() if content["total_results"]]
        assert group["total_results"] == body["total_count"] == len(HISTORIES)
        assert {(key,): content["total_results"] for key, content in group["results"].items()} == totals(expected, 1)

    @pytest.mark.parametrize("surface, group, sub_group", PAIRS)
    def test_both(self, board, surface, group, sub_group):
        body = board.open(surface).get(group_by=FIELDS[group], sub_group_by=FIELDS[sub_group])

        expected = board.expected(group, sub_group)
        assert Counter(listed(body["results"], 2)) == expected
        # A group without items is there too, with a count of 0
        counts = {(key,): content["total_results"] for key, content in body["results"].items()}
        assert {key: count for key, count in counts.items() if count} == totals(expected, 1)
        assert {
            (key, sub_key): content["total_results"]
            for key, outer in body["results"].items()
            for sub_key, content in outer["results"].items()
        } == totals(expected, 2)
        assert body["total_count"] == len(HISTORIES)

    @pytest.mark.parametrize("surface, relation", CASES)
    def test_the_rows_name_what_is_left(self, board, surface, relation):
        board.open(surface)
        for params in ({"group_by": FIELDS[relation]}, {}):
            rows = board.get(**params)["results"]
            rows = rows if not params else [row for body in rows.values() for row in body["results"]]
            for row in rows:
                assert {str(value) for value in row[IDS[relation]]} == board.groups[relation][row["name"]] - {"None"}


@pytest.mark.contract
class TestPages:
    @pytest.mark.parametrize("surface, relation", CASES)
    def test_pages_of_a_grouped_list(self, board, surface, relation):
        board.open(surface)
        shown, page = Counter(), 0
        while True:
            body = board.get(group_by=FIELDS[relation], per_page=2, cursor=f"2:{page}:0")
            assert body["total_count"] == len(HISTORIES)
            shown.update(listed(body["results"], 1))
            page += 1
            if not body["next_page_results"]:
                break

        assert shown == board.expected(relation)

    @pytest.mark.parametrize("surface, relation", CASES)
    def test_load_more_in_a_group(self, board, surface, relation):
        """The page loads more of one group with a filter instead of the grouping."""
        board.open(surface)
        for group, content in board.get(group_by=FIELDS[relation])["results"].items():
            names = [row["name"] for row in content["results"]]
            more = [
                row["name"]
                for page in range(len(names))
                for row in board.get(**{FILTERS[relation]: group}, per_page=1, cursor=f"1:{page}:0")["results"]
            ]
            assert more == names

    @pytest.mark.parametrize("surface, group, sub_group", PAIRS)
    def test_load_more_in_a_sub_group(self, board, surface, group, sub_group):
        board.open(surface)
        for key, outer in board.get(group_by=FIELDS[group], sub_group_by=FIELDS[sub_group])["results"].items():
            for sub_key, content in outer["results"].items():
                body = board.get(**{FILTERS[group]: key, FILTERS[sub_group]: sub_key})
                assert [row["name"] for row in body["results"]] == [row["name"] for row in content["results"]]

    def test_load_more_without_a_cycle(self, board):
        board.open("project")
        CycleIssue.objects.get(issue=board.items["never"]).delete()

        grouped = board.get(group_by="cycle_id")["results"]["None"]["results"]
        assert [row["name"] for row in grouped] == ["never"]
        assert [row["name"] for row in board.get(cycle="None")["results"]] == ["never"]


@pytest.mark.contract
class TestFilteredAndGrouped:
    @pytest.mark.parametrize("surface", SURFACES)
    @pytest.mark.parametrize("grouped", ["module", "label"])
    @pytest.mark.parametrize("filtered", ["module", "label"])
    @pytest.mark.parametrize("value", ["a", "None"])
    def test_a_filter_selects_items_and_keeps_all_their_groups(self, board, surface, filtered, grouped, value):
        board.open(surface)
        wanted = value if value == "None" else str(board.values[filtered][value].id)

        body = board.get(group_by=FIELDS[grouped], **{FILTERS[filtered]: wanted})

        names = {name for name, groups in board.groups[filtered].items() if wanted in groups}
        assert Counter(listed(body["results"] or {}, 1)) == {
            key: count for key, count in board.expected(grouped).items() if key[-1] in names
        }
        assert body["total_count"] == len(names)

    def test_two_none_filters(self, board):
        board.open("project")
        names = {
            name
            for name in board.items
            if board.groups["label"][name] == {"None"} and board.groups["module"][name] == {"None"}
        }

        assert names
        assert {row["name"] for row in board.get(labels="None", module="None")["results"]} == names

    @pytest.mark.parametrize("surface", PRIVATE_SURFACES)
    def test_ordered_by_a_relation(self, board, surface):
        body = board.open(surface).get(group_by=FIELDS["label"], order_by="labels__name")

        assert Counter(listed(body["results"], 1)) == board.expected("label")

    def test_the_list_of_named_items_is_not_grouped(self, board):
        """`issues/list/` answers with a flat list, so an item in two groups is there once."""
        board.open("project")
        board.url = board.url + "list/"
        params = {"issues": ",".join(str(item.id) for item in board.items.values()), "group_by": FIELDS["label"]}

        for fields in ({}, {"fields": "id,name"}):
            assert Counter(row["name"] for row in board.get(**params, **fields)) == dict.fromkeys(HISTORIES, 1)


@pytest.mark.contract
def test_an_archived_module_keeps_its_group(board):
    """As before: the item is grouped under the archived module, but its row does not name it."""
    archived = Module.objects.create(name="old", archived_at=timezone.now(), **board.scope)
    ModuleIssue.objects.create(issue=board.items["never"], module=archived, **board.scope)
    board.open("project")

    groups = board.get(group_by=FIELDS["module"])["results"]
    assert [row["name"] for row in groups[str(archived.id)]["results"]] == ["never"]
    (row,) = [row for row in board.get()["results"] if row["name"] == "never"]
    assert row["module_ids"] == []
