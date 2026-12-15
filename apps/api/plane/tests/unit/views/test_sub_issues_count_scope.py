# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every per-row count of a work item's children applies the guest rule.

A ``sub_issues_count`` annotation, or any other keyword whose value counts
children through ``parent=OuterRef(...)``, must count only the children the
caller may see: it filters with ``guest_visible_issues_q`` and counts only
children in the parent's own project (``project_id=OuterRef(...)``), so the
count matches the sub-work item list. The public board (``plane/space``) has no
guest and shows a published project to everyone; its two sites are named here
and are exempt from the guest filter only: they still count only children in
the parent's own project.
"""

import ast
import pathlib

import pytest

PLANE = pathlib.Path(__file__).resolve().parents[3]

# "<module>:<enclosing function>" of the public-board counts, exempt from the
# guest filter only.
PUBLIC_BOARD_SITES = {
    "space/views/intake.py:list",
    "space/views/issue.py:get",
}


def _counts_children(value):
    for node in ast.walk(value):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg in ("parent", "parent_id") and isinstance(keyword.value, ast.Call):
                    callee = keyword.value.func
                    if isinstance(callee, ast.Name) and callee.id == "OuterRef":
                        return True
    return False


def _rules(value):
    """(applies the guest filter, scopes to the parent's project) for one count."""
    guest_rule = project_scope = False
    for node in ast.walk(value):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "guest_visible_issues_q":
                guest_rule = True
            for keyword in node.keywords:
                if keyword.arg in ("project_id", "project") and isinstance(keyword.value, ast.Call):
                    callee = keyword.value.func
                    if isinstance(callee, ast.Name) and callee.id == "OuterRef":
                        project_scope = True
    return guest_rule, project_scope


def _applies_guest_rule(value):
    return all(_rules(value))


def _child_count_sites():
    """(site, keyword, guest filter, project scope) for every child count in application code."""
    sites = []
    for path in sorted(PLANE.rglob("*.py")):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        module = path.relative_to(PLANE).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg == "sub_issues_count" or (
                        keyword.arg not in ("parent", "parent_id") and _counts_children(keyword.value)
                    ):
                        sites.append((f"{module}:{function.name}", keyword.arg, *_rules(keyword.value)))
    return sites


@pytest.mark.unit
class TestEveryChildCountAppliesTheGuestRule:
    def test_the_scan_finds_the_known_counts(self):
        sites = _child_count_sites()
        # The app issue list, the sub-work item list and the two public-board sites at least.
        assert len(sites) >= 30
        assert PUBLIC_BOARD_SITES <= {site for site, _, _, _ in sites}

    def test_every_count_outside_the_public_board_applies_the_guest_filter(self):
        unfiltered = sorted(
            f"{site} ({keyword})"
            for site, keyword, guest_rule, _ in _child_count_sites()
            if not guest_rule and site not in PUBLIC_BOARD_SITES
        )
        assert unfiltered == []

    def test_every_count_counts_only_the_parents_own_project(self):
        """The public board included: its exemption is from the guest filter only."""
        unscoped = sorted(
            f"{site} ({keyword})" for site, keyword, _, project_scope in _child_count_sites() if not project_scope
        )
        assert unscoped == []

    def test_the_public_board_sites_are_only_in_plane_space(self):
        assert all(site.startswith("space/") for site in PUBLIC_BOARD_SITES)

    @pytest.mark.parametrize(
        "source,scoped",
        [
            ('Issue.objects.annotate(sub_issues_count=Issue.issue_objects.filter(parent=OuterRef("id")))', False),
            (
                'Issue.objects.annotate(sub_issues_count=Issue.issue_objects.filter(parent=OuterRef("id"))'
                ".filter(guest_visible_issues_q(user_id)))",
                False,
            ),
            (
                'Issue.objects.annotate(sub_issues_count=Issue.issue_objects.filter(parent=OuterRef("id"), '
                'project_id=OuterRef("project_id")).filter(guest_visible_issues_q(user_id)))',
                True,
            ),
        ],
    )
    def test_the_rule_needs_both_the_guest_filter_and_the_project(self, source, scoped):
        call = ast.parse(source).body[0].value
        assert _applies_guest_rule(call.keywords[0].value) is scoped
