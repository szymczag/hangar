# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""No request body reaches the recursive JSON decoder without a depth check.

The C decoder recurses once per nesting level on the C stack. Django's
synchronous code runs on asgiref worker threads, whose stack overflows long
before Python's recursion limit, so an over-deep body used to kill the API
worker with SIGSEGV instead of failing the request. A body nested deeper than
MAX_REQUEST_JSON_DEPTH is now refused with 400 before it is decoded.
"""

import json
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest import mock
from uuid import uuid4

import pytest
from django.db import connection
from rest_framework import status

import plane
from plane.db.models import Page, Project, ProjectMember, ProjectPage
from plane.utils.json_depth import MAX_REQUEST_JSON_DEPTH

API_ROOT = str(Path(plane.__file__).resolve().parents[1])


def page_url(workspace, project, page):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/description/"


def _depth(value):
    if isinstance(value, dict):
        return 1 + max((_depth(item) for item in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_depth(item) for item in value), default=0)
    return 0


def editor_document(list_levels, marks=(), blockquote=False):
    """A rich-text document as the editor saves it: bullet lists nested
    ``list_levels`` deep inside a callout in a table cell, the innermost item
    holding marked text (``marks`` is a list of mark objects)."""
    text = {"type": "text", "text": "deepest item"}
    if marks:
        text["marks"] = list(marks)
    node = {"type": "paragraph", "attrs": {"textAlign": None}, "content": [text]}
    if blockquote:
        node = {"type": "blockquote", "content": [node]}
    for level in range(list_levels):
        item = {
            "type": "listItem",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": f"{level}"}]}],
        }
        item["content"].append(node)
        node = {"type": "bulletList", "content": [item]}
    callout = {"type": "calloutComponent", "attrs": {"data-icon-name": "info"}, "content": [node]}
    cell = {"type": "tableCell", "attrs": {"colspan": 1, "rowspan": 1}, "content": [callout]}
    table = {"type": "table", "content": [{"type": "tableRow", "content": [cell]}]}
    return {"type": "doc", "content": [table]}


def body_at_depth(depth):
    """The deepest page save that fits ``depth`` levels, as a request body."""
    mark_choices = [(), ({"type": "bold"},), ({"type": "link", "attrs": {"href": "https://hangar.test/"}},)]
    for list_levels in range(depth // 4, 0, -1):
        for marks in mark_choices:
            for blockquote in (False, True):
                body = {
                    "description_html": "<p>deep</p>",
                    "description_json": editor_document(list_levels, marks, blockquote),
                }
                if _depth(body) == depth:
                    return body
    raise AssertionError(f"no document of depth {depth}")


@pytest.fixture
def page(db, workspace, create_user):
    project = Project.objects.create(
        name="Depth", identifier=f"D{uuid4().hex[:4]}", workspace=workspace, created_by=create_user
    )
    ProjectMember.objects.create(project=project, workspace=workspace, member=create_user, role=20, is_active=True)
    page = Page.objects.create(workspace=workspace, owned_by=create_user, access=Page.PUBLIC_ACCESS, name="Page")
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page, project


def save_page(client, workspace, project, page, body):
    with (
        mock.patch("plane.app.views.page.base.page_transaction.delay"),
        mock.patch("plane.app.views.page.base.track_page_version.delay"),
    ):
        return client.patch(page_url(workspace, project, page), json.dumps(body), content_type="application/json")


# Runs one request in a child process, on a thread with a 512 KiB stack: the
# old parser overflows it at about 4,100 levels (the API image's 1 MiB thread
# stack at about 8,200), so the outcome does not depend on the C library or the
# test runner. The child uses this worker's test database and Redis database.
CHILD = textwrap.dedent(
    """
    import json, sys, threading

    sys.path.insert(0, sys.argv[1])
    args = json.loads(sys.argv[2])

    import django

    django.setup()
    from django.db import connections
    from django.test import Client
    from django.test.utils import setup_test_environment

    setup_test_environment()
    connections.settings["default"]["NAME"] = args["database"]
    if args["unchecked"]:
        # Positive control: the same request with the parser's depth check off.
        import plane.utils.parsers

        plane.utils.parsers.json_depth_exceeds = lambda *a, **k: False
    levels = args["levels"]
    body = args["prefix"] + "[" * levels + "]" * levels + args["suffix"]
    result = {}

    def run():
        client = Client()
        if args["user_id"]:
            from plane.db.models import User

            client.force_login(User.objects.get(id=args["user_id"]))
        response = client.generic(args["method"], args["path"], body, content_type="application/json")
        result["status"] = response.status_code
        result["body"] = response.content.decode()[:500]
        connections.close_all()

    threading.stack_size(512 * 1024)
    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    print(json.dumps(result))
    """
)


def request_in_small_thread(method, path, prefix, suffix, levels=100_000, user_id=None):
    control = _run_child(method, path, prefix, suffix, levels, user_id, unchecked=True)
    # The harness reaches the crash: without the check the decoder kills the child.
    assert control.returncode in (-11, 139), (control.returncode, control.stderr[-3000:])
    completed = _run_child(method, path, prefix, suffix, levels, user_id, unchecked=False)
    assert completed.returncode == 0, (completed.returncode, completed.stderr[-3000:])
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _run_child(method, path, prefix, suffix, levels, user_id, unchecked):
    args = {
        "unchecked": unchecked,
        "database": connection.settings_dict["NAME"],
        "method": method,
        "path": path,
        "prefix": prefix,
        "suffix": suffix,
        "levels": levels,
        "user_id": str(user_id) if user_id else None,
    }
    return subprocess.run(
        [sys.executable, "-c", CHILD, API_ROOT, json.dumps(args)], capture_output=True, text=True, timeout=120
    )


@pytest.mark.contract
@pytest.mark.django_db(transaction=True)
class TestOverDeepBodiesOnAThread:
    def test_anonymous_endpoint_answers_400(self):
        result = request_in_small_thread(
            "POST", "/auth/spaces/magic-generate/", '{"email": "depth@hangar.test", "x": ', "}"
        )
        assert result["status"] == 400, result
        assert json.loads(result["body"])["error_code"] == "json_too_deep"

    def test_authenticated_endpoint_answers_400(self, workspace, create_user, page):
        page, project = page
        result = request_in_small_thread(
            "PATCH",
            page_url(workspace, project, page),
            '{"description_html": "<p>x</p>", "description_json": ',
            "}",
            user_id=create_user.id,
        )
        assert result["status"] == 400, result
        assert json.loads(result["body"])["error_code"] == "json_too_deep"
        page.refresh_from_db()
        assert page.description_json == {}


@pytest.mark.contract
@pytest.mark.django_db
class TestDepthLimitOnRealEndpoints:
    def test_editor_document_at_the_limit_saves(self, session_client, workspace, page):
        page, project = page
        body = body_at_depth(MAX_REQUEST_JSON_DEPTH)
        assert _depth(body) == MAX_REQUEST_JSON_DEPTH

        response = save_page(session_client, workspace, project, page, body)

        assert response.status_code == status.HTTP_200_OK, response.content[:500]
        page.refresh_from_db()
        assert page.description_json == body["description_json"]

    def test_one_level_over_the_limit_is_refused_and_not_saved(self, session_client, workspace, page):
        page, project = page
        body = body_at_depth(MAX_REQUEST_JSON_DEPTH + 1)

        response = save_page(session_client, workspace, project, page, body)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "error_code": "json_too_deep",
            "detail": f"JSON parse error - nested deeper than {MAX_REQUEST_JSON_DEPTH} levels",
        }
        page.refresh_from_db()
        assert page.description_json == {}

    def test_a_typical_deep_document_saves(self, session_client, workspace, page):
        # Twelve nested lists in a callout in a table, far inside the limit.
        page, project = page
        body = {"description_html": "<p>x</p>", "description_json": editor_document(12, [{"type": "italic"}])}
        assert _depth(body) < MAX_REQUEST_JSON_DEPTH // 3

        response = save_page(session_client, workspace, project, page, body)

        assert response.status_code == status.HTTP_200_OK
        page.refresh_from_db()
        assert page.description_json == body["description_json"]

    def test_anonymous_over_deep_body_in_process(self, api_client):
        body = '{"email": "depth@hangar.test", "x": ' + "[" * 10_000 + "]" * 10_000 + "}"
        response = api_client.post("/auth/spaces/magic-generate/", body, content_type="application/json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
