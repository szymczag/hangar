# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The restricted-guest rule is written out only in ``plane/utils/guest_visibility.py``.

Every use of ``guest_view_all_features`` in code (names, attributes, keyword
arguments and lookup strings; comments and docstrings do not count) must be in
that module or in one of the files below, each pinned to its count. The files
below read the flag for the shared module (asset) or use it for something other
than the work-item rule: the model and its serializers, project copy, and the
page and view visibility, which limits a restricted guest to the pages and views
they own. A new work-item check must call the shared module instead; a new
non-work-item use needs its count raised here, in review.
"""

import ast
import pathlib
from collections import Counter

import pytest

PLANE = pathlib.Path(__file__).resolve().parents[3]
FLAG = "guest_view_all_features"
SHARED_MODULE = "utils/guest_visibility.py"

ALLOWED = {
    # The field itself and the serializers and copy that carry it.
    "db/models/project.py": 1,
    "api/serializers/project.py": 1,
    "app/views/project/base.py": 1,
    "ext/services/project_copy.py": 1,
    # Reads the flag with the caller's membership row and passes both to
    # ``is_restricted_membership``.
    "db/models/asset.py": 2,
    # Pages and views: a restricted guest sees only the pages and views they own.
    "app/permissions/page.py": 1,
    "utils/permissions/page.py": 1,
    "app/views/page/base.py": 2,
    "app/views/page/live.py": 1,
    "app/views/view/base.py": 2,
    "app/views/search/base.py": 4,
    "app/serializers/favorite.py": 1,
}


def _docstring_nodes(tree):
    docstrings = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list):
            for statement in body:
                if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
                    docstrings.add(id(statement.value))
    return docstrings


def _flag_uses(source):
    tree = ast.parse(source)
    docstrings = _docstring_nodes(tree)
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and FLAG in node.id:
            count += 1
        elif isinstance(node, ast.Attribute) and FLAG in node.attr:
            count += 1
        elif isinstance(node, ast.keyword) and node.arg and FLAG in node.arg:
            count += 1
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and FLAG in node.value
            and id(node) not in docstrings
        ):
            count += 1
    return count


def _uses_outside_shared_module():
    uses = Counter()
    for path in PLANE.rglob("*.py"):
        relative = path.relative_to(PLANE).as_posix()
        if relative == SHARED_MODULE or relative.startswith("tests/") or "/migrations/" in relative:
            continue
        count = _flag_uses(path.read_text())
        if count:
            uses[relative] = count
    return uses


@pytest.mark.unit
def test_rule_is_not_written_out_outside_the_shared_module():
    assert dict(_uses_outside_shared_module()) == ALLOWED


@pytest.mark.unit
def test_scanner_finds_a_written_out_copy():
    copy = (
        "ProjectMember.objects.filter(role=5, project__guest_view_all_features=False)\n"
        "Q(project__guest_view_all_features=True)\n"
        "Q(**{'project__guest_view_all_features': True})\n"
        "project.guest_view_all_features\n"
    )
    assert _flag_uses(copy) == 4


@pytest.mark.unit
def test_scanner_ignores_comments_and_docstrings():
    source = '"""guest_view_all_features"""\n# guest_view_all_features\ndef f():\n    """guest_view_all_features"""\n'
    assert _flag_uses(source) == 0
