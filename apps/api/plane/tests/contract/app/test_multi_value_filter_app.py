# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A work item that matches several values of one filter is listed and counted once (#707)."""

import json
from collections import Counter

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    Cycle,
    CycleIssue,
    DeployBoard,
    Issue,
    IssueAssignee,
    IssueLabel,
    IssueMention,
    IssueSubscriber,
    Label,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)

# relation -> (rich filter, legacy filter)
RELATIONS = {
    "label": ("label_id__in", "labels"),
    "assignee": ("assignee_id__in", "assignees"),
    "module": ("module_id__in", "module"),
    "cycle": ("cycle_id__in", "cycle"),
    "mention": ("mention_id__in", "mentions"),
    "subscriber": ("subscriber_id__in", "subscriber"),
}

PROJECT = "/api/workspaces/{slug}/projects/{project}"
ENDPOINTS = {
    "project list": (f"{PROJECT}/issues/", {}),
    "project board": (f"{PROJECT}/issues/", {"group_by": "state_id"}),
    "project board with swimlanes": (f"{PROJECT}/issues/", {"group_by": "state_id", "sub_group_by": "priority"}),
    "gantt and spreadsheet": (f"{PROJECT}/issues-detail/", {}),
    "cycle list": (f"{PROJECT}/cycles/{{cycle}}/cycle-issues/", {}),
    "cycle board": (f"{PROJECT}/cycles/{{cycle}}/cycle-issues/", {"group_by": "state_id"}),
    "module list": (f"{PROJECT}/modules/{{module}}/issues/", {}),
    "module board": (f"{PROJECT}/modules/{{module}}/issues/", {"group_by": "state_id"}),
    "archived list": (f"{PROJECT}/archived-issues/", {}),
    "archived board": (f"{PROJECT}/archived-issues/", {"group_by": "state_id"}),
    "workspace view": ("/api/workspaces/{slug}/issues/", {}),
    "profile list": ("/api/workspaces/{slug}/user-issues/{user}/", {}),
    "profile board": ("/api/workspaces/{slug}/user-issues/{user}/", {"group_by": "state_id"}),
}


class Board:
    """Items "both", "one" and "deleted" relate to the values a and b, "none" to neither.

    "deleted" had b, and that relation is soft-deleted.
    """

    def __init__(self, workspace, user):
        self.workspace, self.user = workspace, user
        self.project = Project.objects.create(name="Board", identifier="BRD", workspace=workspace, created_by=user)
        ProjectMember.objects.create(project=self.project, member=user, workspace=workspace, role=20)
        State.objects.create(name="Todo", group="unstarted", project=self.project, default=True)
        scope = {"project": self.project, "workspace": workspace}

        self.items = {}
        for name in ("both", "one", "deleted", "none"):
            item = Issue(name=name, **scope)
            item.save(created_by_id=user.id)
            self.items[name] = item

        people = [User.objects.create(email=f"{name}@example.com", username=name) for name in ("ann", "bob")]
        for person in people:
            WorkspaceMember.objects.create(workspace=workspace, member=person, role=15)
            ProjectMember.objects.create(member=person, role=15, **scope)

        self.values = {
            "label": [Label.objects.create(name=name, **scope) for name in "ab"],
            "module": [Module.objects.create(name=name, **scope) for name in "ab"],
            "cycle": [Cycle.objects.create(name=name, owned_by=user, **scope) for name in "ab"],
            "assignee": people,
            "mention": people,
            "subscriber": people,
        }
        through = {
            "label": IssueLabel,
            "module": ModuleIssue,
            "cycle": CycleIssue,
            "assignee": IssueAssignee,
            "mention": IssueMention,
            "subscriber": IssueSubscriber,
        }
        for relation, (a, b) in self.values.items():
            for item, value, deleted_at in (
                ("both", a, None),
                ("both", b, None),
                ("one", a, None),
                ("deleted", b, timezone.now()),
            ):
                through[relation].objects.create(
                    issue=self.items[item], deleted_at=deleted_at, **{relation: value}, **scope
                )

        # A cycle and a module that hold every item, for their own lists
        self.cycle = Cycle.objects.create(name="all", owned_by=user, **scope)
        self.module = Module.objects.create(name="all", **scope)
        for item in self.items.values():
            CycleIssue.objects.create(issue=item, cycle=self.cycle, **scope)
            ModuleIssue.objects.create(issue=item, module=self.module, **scope)

    def ids(self, relation):
        return [str(value.id) for value in self.values[relation]]

    def get(self, client, endpoint, **params):
        path, extra = ENDPOINTS[endpoint]
        if endpoint.startswith("archived"):
            Issue.objects.filter(project=self.project).update(archived_at=timezone.now())
        url = path.format(
            slug=self.workspace.slug,
            project=self.project.id,
            cycle=self.cycle.id,
            module=self.module.id,
            user=self.user.id,
        )
        response = client.get(url, {**extra, **params})
        assert response.status_code == 200, response.data
        return response.data


@pytest.fixture
def board(db, workspace, create_user):
    return Board(workspace, create_user)


def leaves(results):
    """Every list of rows in a flat, grouped or sub-grouped answer."""
    if isinstance(results, dict) and "results" not in results:
        return [leaf for group in results.values() for leaf in leaves(group["results"])]
    return [results]


def names(body):
    return sorted(row["name"] for leaf in leaves(body["results"]) for row in leaf)


def rich(**conditions):
    return {"filters": json.dumps(conditions)}


@pytest.mark.contract
class TestSeveralValuesOfOneFilter:
    @pytest.mark.parametrize("relation", RELATIONS)
    @pytest.mark.parametrize("endpoint", ENDPOINTS)
    def test_rich_filter_lists_each_item_once(self, session_client, board, endpoint, relation):
        body = board.get(session_client, endpoint, **rich(**{RELATIONS[relation][0]: ",".join(board.ids(relation))}))

        assert names(body) == ["both", "one"]
        assert body["total_count"] == 2

    @pytest.mark.parametrize("relation", RELATIONS)
    @pytest.mark.parametrize("endpoint", ENDPOINTS)
    def test_legacy_filter_lists_each_item_once(self, session_client, board, endpoint, relation):
        body = board.get(session_client, endpoint, **{RELATIONS[relation][1]: ",".join(board.ids(relation))})

        # The legacy mention filter does not look at soft deletion
        expected = ["both", "deleted", "one"] if relation == "mention" else ["both", "one"]
        assert names(body) == expected
        assert body["total_count"] == len(expected)

    @pytest.mark.parametrize("endpoint", ENDPOINTS)
    def test_filters_on_several_relations(self, session_client, board, endpoint):
        conditions = {RELATIONS[relation][0]: ",".join(board.ids(relation)) for relation in RELATIONS}
        legacy = {RELATIONS[relation][1]: ",".join(board.ids(relation)) for relation in RELATIONS}

        for params in (rich(**conditions), legacy, {**rich(**conditions), **legacy}):
            body = board.get(session_client, endpoint, **params)
            assert (names(body), body["total_count"]) == (["both", "one"], 2)

    def test_a_page_is_filled_with_different_items(self, session_client, board):
        params = {"label_id__in": ",".join(board.ids("label"))}
        pages = [
            board.get(session_client, "gantt and spreadsheet", per_page=1, cursor=f"1:{page}:0", **rich(**params))
            for page in range(2)
        ]

        assert sorted(names(pages[0]) + names(pages[1])) == ["both", "one"]
        assert [page["next_page_results"] for page in pages] == [True, False]

    @pytest.mark.parametrize("style", [0, 1], ids=["rich", "legacy"])
    @pytest.mark.parametrize("filtered", ["label", "assignee", "module"])
    @pytest.mark.parametrize(
        "group_by, relation",
        [("labels__id", "label"), ("assignees__id", "assignee"), ("issue_module__module_id", "module")],
    )
    @pytest.mark.parametrize("sub_group_by", [None, "state_id"])
    def test_board_grouped_by_the_relation_shows_an_item_once_in_each_group(
        self, session_client, board, group_by, relation, filtered, style, sub_group_by
    ):
        value = {RELATIONS[filtered][style]: ",".join(board.ids(filtered))}
        params = {"group_by": group_by, **({"sub_group_by": sub_group_by} if sub_group_by else {})}

        body = board.get(session_client, "project list", **params, **(value if style else rich(**value)))

        a, b = board.ids(relation)
        shown = Counter(
            (group, row["name"])
            for group, content in body["results"].items()
            for leaf in leaves(content["results"])
            for row in leaf
        )
        assert {key: count for key, count in shown.items() if key[0] in (a, b)} == {
            (a, "both"): 1,
            (b, "both"): 1,
            (a, "one"): 1,
        }
        assert set(shown.values()) == {1}
        assert (body["results"][a]["total_results"], body["results"][b]["total_results"]) == (2, 1)

    def test_public_board_lists_each_item_once(self, board):
        published = DeployBoard.objects.create(
            entity_name="project",
            entity_identifier=board.project.id,
            project=board.project,
            workspace=board.workspace,
        )

        for params in ({}, {"group_by": "state_id"}):
            response = APIClient().get(
                f"/api/public/anchor/{published.anchor}/issues/", {"labels": ",".join(board.ids("label")), **params}
            )
            assert response.status_code == 200, response.data
            assert (names(response.data), response.data["total_count"]) == (["both", "one"], 2)


@pytest.mark.contract
class TestFilterMeaning:
    """Soft-deleted relations, AND, OR and NOT select the same items as when the filters were joins."""

    @pytest.mark.parametrize(
        "expression, expected",
        [
            (lambda a, b, u: {"label_id": a}, ["both", "one"]),
            (lambda a, b, u: {"label_id": b}, ["both"]),
            (lambda a, b, u: {"or": [{"label_id": b}, {"assignee_id": u}]}, ["both", "one"]),
            (lambda a, b, u: {"and": [{"label_id__in": f"{a},{b}"}, {"assignee_id": u}]}, ["both", "one"]),
            (lambda a, b, u: {"and": [{"label_id__in": f"{a},{b}"}, {"label_id": b}]}, ["both"]),
            # ANDed conditions on one relation look for a single related row that meets them all
            (lambda a, b, u: {"and": [{"label_id": a}, {"label_id": b}]}, []),
            (lambda a, b, u: {"and": [{"label_id": a}, {"not": {"label_id": b}}]}, ["both", "one"]),
            (lambda a, b, u: {"not": {"label_id": a}}, ["deleted", "none"]),
            (lambda a, b, u: {"not": {"or": [{"label_id": b}, {"assignee_id": u}]}}, ["deleted", "none"]),
            (lambda a, b, u: {"not": {"not": {"label_id__in": f"{a},{b}"}}}, ["both", "one"]),
        ],
    )
    def test_nested_conditions(self, session_client, board, expression, expected):
        a, b = board.ids("label")
        body = board.get(session_client, "gantt and spreadsheet", **rich(**expression(a, b, board.ids("assignee")[0])))

        assert names(body) == expected
        assert body["total_count"] == len(expected)

    @pytest.mark.parametrize("relation, endpoint", [("cycle", "cycle list"), ("module", "module list")])
    def test_negation_on_the_relation_the_list_is_built_from(self, session_client, board, relation, endpoint):
        """These lists already join the relation, and there a negated condition looks at every related row."""
        a, b = board.ids(relation)
        body = board.get(
            session_client, endpoint, **rich(**{"and": [{f"{relation}_id": a}, {"not": {f"{relation}_id": b}}]})
        )

        assert (names(body), body["total_count"]) == (["one"], 1)

    def test_legacy_none_filter(self, session_client, board):
        """An item that lost its last label has none, like one that never had any."""
        body = board.get(session_client, "gantt and spreadsheet", labels="None")

        assert (names(body), body["total_count"]) == (["deleted", "none"], 2)

    @pytest.mark.parametrize("name", [rich_name for rich_name, _ in RELATIONS.values()] + ["state_id__in"])
    def test_json_array_means_every_value(self, session_client, board, name):
        relation = name.removesuffix("_id__in")
        values = board.ids(relation) if relation in RELATIONS else [str(board.items["both"].state_id)] * 2
        for value in (values, values[::-1]):
            array = board.get(session_client, "project list", **rich(**{name: value}))
            string = board.get(session_client, "project list", **rich(**{name: ",".join(value)}))

            assert names(array) == names(string)
            assert "one" in names(array)
