# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The restricted-guest rule for work items, pinned across every caller.

One table of callers (role, ``guest_view_all_features``, membership state)
runs against every path that applies the rule: the shared functions in
``plane/utils/guest_visibility.py``, the app and external API endpoints, the
export task and the file asset checks. Each probe answers which of two work
items the caller can see: one they created (``own``) and one an admin created
(``foreign``).

* admins, members and guests of a project with ``guest_view_all_features`` on
  see both;
* a restricted guest (GUEST, flag off) sees only their own;
* an inactive guest sees neither through the endpoints and the export, which
  require active membership;
* a soft-deleted membership row does not count: a restricted guest who also
  has a soft-deleted, still active ADMIN row is a restricted guest.
"""

from unittest.mock import patch
from uuid import uuid4
import json
import zipfile

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from plane.bgtasks.export_task import issue_export_task
from plane.db.models import (
    APIToken,
    Cycle,
    CycleIssue,
    ExporterHistory,
    FileAsset,
    Intake,
    IntakeIssue,
    Issue,
    IssueRelation,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.utils.file_asset_permissions import visible_work_item_fields
from plane.utils.guest_visibility import (
    guest_cannot_view_issue,
    guest_visible_issues_q,
    is_restricted_guest,
    issue_hidden_from_user,
    restricted_guest_hides,
    visible_issues_q,
)

BOTH = {"own", "foreign"}
OWN = {"own"}
NONE = set()

# (case, workspace role, project role, project membership active,
#  guest_view_all_features, extra soft-deleted ADMIN row, expected through
#  endpoints, expected from the rule on its own)
CASES = [
    ("admin", 20, 20, True, False, False, BOTH, BOTH),
    ("member", 15, 15, True, False, False, BOTH, BOTH),
    ("guest_view_all", 5, 5, True, True, False, BOTH, BOTH),
    ("restricted_guest", 5, 5, True, False, False, OWN, OWN),
    ("inactive_guest", 5, 5, False, False, False, NONE, BOTH),
    ("restricted_guest_with_deleted_admin_row", 5, 5, True, False, True, OWN, OWN),
]


class World:
    """A project with an admin, one caller, and pairs of work items."""

    def __init__(self, workspace, admin, case):
        _, ws_role, pm_role, active, view_all, deleted_admin_row, self.expected, self.rule_expected = case
        self.workspace = workspace
        self.admin = admin
        self.project = Project.objects.create(
            name="Rule Project",
            identifier="RULE",
            workspace=workspace,
            guest_view_all_features=view_all,
            intake_view=True,
        )
        ProjectMember.objects.create(project=self.project, member=admin, workspace=workspace, role=20)
        unique_id = uuid4().hex[:8]
        self.user = User.objects.create(email=f"caller-{unique_id}@plane.so", username=f"caller_{unique_id}")
        WorkspaceMember.objects.create(workspace=workspace, member=self.user, role=ws_role)
        if deleted_admin_row:
            # bulk_create skips ProjectMember.save, which would add a second
            # ProjectUserProperty for the same user and project.
            ProjectMember.objects.bulk_create(
                [
                    ProjectMember(
                        project=self.project,
                        member=self.user,
                        workspace=workspace,
                        role=20,
                        is_active=True,
                        deleted_at=timezone.now(),
                    )
                ]
            )
        ProjectMember.objects.create(
            project=self.project, member=self.user, workspace=workspace, role=pm_role, is_active=active
        )
        self.state = State.objects.create(
            name="Todo", project=self.project, workspace=workspace, group="backlog", default=True
        )
        self.issues = self._pair("Rule")
        self.parent = self._issue("Rule parent", self.user)
        self.children = self._pair("Rule child", parent=self.parent)
        self.intake = Intake.objects.create(name="Intake", project=self.project, workspace=workspace, is_default=True)
        self.intake_issues = self._pair("Rule intake")
        for issue in self.intake_issues.values():
            intake_issue = IntakeIssue(intake=self.intake, issue=issue, project=self.project, workspace=workspace)
            intake_issue.save(created_by_id=issue.created_by_id)

    def _issue(self, name, author, parent=None):
        issue = Issue(name=name, project=self.project, workspace=self.workspace, state=self.state, parent=parent)
        issue.save(created_by_id=author.id)
        return issue

    def _pair(self, name, parent=None):
        return {
            "own": self._issue(f"{name} own", self.user, parent),
            "foreign": self._issue(f"{name} foreign", self.admin, parent),
        }

    @property
    def base(self):
        return f"/api/workspaces/{self.workspace.slug}/projects/{self.project.id}"

    @property
    def v1(self):
        return f"/api/v1/workspaces/{self.workspace.slug}/projects/{self.project.id}"

    def app_client(self):
        client = APIClient()
        client.force_authenticate(user=self.user)
        return client

    def v1_client(self):
        client = APIClient()
        client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=self.user, label="rule").token)
        return client


def _listed(response, pair):
    """The labels of ``pair`` whose ids appear in a successful response."""
    if response.status_code != 200:
        return set()
    body = response.content.decode()
    return {label for label, issue in pair.items() if str(issue.id) in body}


def _each(pair, request):
    """The labels of ``pair`` for which ``request(issue)`` succeeds."""
    return {label for label, issue in pair.items() if request(issue).status_code in (200, 201)}


def _ids_param(pair):
    return ",".join(str(issue.id) for issue in pair.values())


# --- app endpoints ----------------------------------------------------------


def app_issue_list_by_ids(w):
    return _listed(w.app_client().get(f"{w.base}/issues/list/", {"issues": _ids_param(w.issues)}), w.issues)


def app_issue_list(w):
    return _listed(w.app_client().get(f"{w.base}/issues/"), w.issues)


def app_issue_retrieve(w):
    client = w.app_client()
    return _each(w.issues, lambda issue: client.get(f"{w.base}/issues/{issue.id}/"))


def app_issue_paginated(w):
    return _listed(w.app_client().get(f"{w.base}/v2/issues/"), w.issues)


def app_issue_detail(w):
    return _listed(w.app_client().get(f"{w.base}/issues-detail/", {"issues": _ids_param(w.issues)}), w.issues)


def app_issue_identifier(w):
    client = w.app_client()
    return _each(
        w.issues,
        lambda issue: client.get(f"/api/workspaces/{w.workspace.slug}/work-items/RULE-{issue.sequence_id}/"),
    )


def app_sub_issues(w):
    return _listed(w.app_client().get(f"{w.base}/issues/{w.parent.id}/sub-issues/"), w.children)


def app_comment_create(w):
    client = w.app_client()
    return _each(
        w.issues,
        lambda issue: client.post(
            f"{w.base}/issues/{issue.id}/comments/", {"comment_html": "<p>hi</p>"}, format="json"
        ),
    )


def app_description_versions(w):
    client = w.app_client()
    return _each(w.issues, lambda issue: client.get(f"{w.base}/work-items/{issue.id}/description-versions/"))


def app_intake_list(w):
    return _listed(w.app_client().get(f"{w.base}/intake-issues/"), w.intake_issues)


def app_intake_retrieve(w):
    client = w.app_client()
    return _each(w.intake_issues, lambda issue: client.get(f"{w.base}/intake-issues/{issue.id}/"))


def app_intake_description_versions(w):
    client = w.app_client()
    return _each(
        w.intake_issues, lambda issue: client.get(f"{w.base}/intake-work-items/{issue.id}/description-versions/")
    )


def app_search_issues(w):
    return _listed(w.app_client().get(f"{w.base}/search-issues/"), w.issues)


def app_global_search(w):
    response = w.app_client().get(f"/api/workspaces/{w.workspace.slug}/search/", {"entities": "issue"})
    return _listed(response, w.issues)


def app_global_search_intake(w):
    response = w.app_client().get(f"/api/workspaces/{w.workspace.slug}/search/", {"entities": "intake"})
    return _listed(response, w.intake_issues)


def app_entity_search(w):
    response = w.app_client().get(
        f"/api/workspaces/{w.workspace.slug}/entity-search/", {"query_type": "issue", "count": 50}
    )
    return _listed(response, w.issues)


def app_entity_search_project(w):
    response = w.app_client().get(
        f"/api/workspaces/{w.workspace.slug}/entity-search/",
        {"query_type": "issue", "count": 50, "project_id": str(w.project.id)},
    )
    return _listed(response, w.issues)


def app_workspace_view_issues(w):
    return _listed(w.app_client().get(f"/api/workspaces/{w.workspace.slug}/issues/"), w.issues)


def app_user_profile_issues(w):
    # The admin's work items, as the caller sees them: assign both to the admin.
    for issue in w.issues.values():
        issue.assignees.add(w.admin, through_defaults={"workspace": w.workspace, "project": w.project})
    response = w.app_client().get(f"/api/workspaces/{w.workspace.slug}/user-issues/{w.admin.id}/")
    return _listed(response, w.issues)


def app_user_profile_counts(w):
    # The per-project counts need a workspace role of at least MEMBER.
    WorkspaceMember.objects.filter(workspace=w.workspace, member=w.user).update(role=15)
    for issue in w.issues.values():
        issue.assignees.add(w.admin, through_defaults={"workspace": w.workspace, "project": w.project})
    response = w.app_client().get(f"/api/workspaces/{w.workspace.slug}/user-profile/{w.admin.id}/")
    assert response.status_code == 200, response.data
    counts = {row["id"]: row["assigned_issues"] for row in response.data["project_data"]}
    assigned = counts.get(w.project.id, 0)
    return {0: set(), 1: {"own"}, 2: BOTH}[assigned]


# --- external API (v1) ------------------------------------------------------


def v1_issue_list(w):
    return _listed(w.v1_client().get(f"{w.v1}/work-items/"), w.issues)


def v1_issue_detail(w):
    client = w.v1_client()
    return _each(w.issues, lambda issue: client.get(f"{w.v1}/work-items/{issue.id}/"))


def v1_issue_search(w):
    response = w.v1_client().get(f"/api/v1/workspaces/{w.workspace.slug}/work-items/search/", {"search": "Rule"})
    return _listed(response, w.issues)


def v1_relations(w):
    for issue in w.issues.values():
        IssueRelation.objects.create(
            workspace=w.workspace, project=w.project, issue=w.parent, related_issue=issue, relation_type="relates_to"
        )
    return _listed(w.v1_client().get(f"{w.v1}/work-items/{w.parent.id}/relations/"), w.issues)


def v1_cycle_issues(w):
    cycle = Cycle.objects.create(name="Cycle", project=w.project, workspace=w.workspace, owned_by=w.admin)
    for issue in w.issues.values():
        CycleIssue.objects.create(workspace=w.workspace, project=w.project, cycle=cycle, issue=issue)
    return _listed(w.v1_client().get(f"{w.v1}/cycles/{cycle.id}/cycle-issues/"), w.issues)


def v1_module_issues(w):
    module = Module.objects.create(name="Module", project=w.project, workspace=w.workspace)
    for issue in w.issues.values():
        ModuleIssue.objects.create(workspace=w.workspace, project=w.project, module=module, issue=issue)
    return _listed(w.v1_client().get(f"{w.v1}/modules/{module.id}/module-issues/"), w.issues)


def v1_intake_list(w):
    return _listed(w.v1_client().get(f"{w.v1}/intake-issues/"), w.intake_issues)


def v1_intake_detail(w):
    client = w.v1_client()
    return _each(w.intake_issues, lambda issue: client.get(f"{w.v1}/intake-issues/{issue.id}/"))


# --- background task and file assets ----------------------------------------


def export_task(w):
    exporter = ExporterHistory.objects.create(
        workspace=w.workspace, project=[w.project.id], initiated_by=w.user, provider="json", type="issue_exports"
    )
    with patch("plane.bgtasks.export_task.upload_to_s3") as upload:
        issue_export_task(
            provider="json",
            workspace_id=w.workspace.id,
            project_ids=[str(w.project.id)],
            token_id=exporter.token,
            multiple=False,
            slug=w.workspace.slug,
        )
    if not upload.called:
        return set()
    with zipfile.ZipFile(upload.call_args.args[0]) as archive:
        names = {row["name"] for f in archive.namelist() for row in json.loads(archive.read(f))}
    return {label for label, issue in w.issues.items() if issue.name in names}


def asset_project_access(w):
    visible = set()
    for label, issue in w.issues.items():
        asset = FileAsset.objects.create(
            attributes={"name": "a.png", "type": "image/png", "size": 1},
            asset=f"{w.workspace.id}/{uuid4().hex}-a.png",
            size=1,
            workspace=w.workspace,
            project=w.project,
            issue_id=issue.id,
            entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
            is_uploaded=True,
        )
        if asset.is_project_accessible_to(w.user):
            visible.add(label)
    return visible


ENDPOINT_PROBES = [
    app_issue_list_by_ids,
    app_issue_list,
    app_issue_retrieve,
    app_issue_paginated,
    app_issue_detail,
    app_issue_identifier,
    app_sub_issues,
    app_comment_create,
    app_description_versions,
    app_intake_list,
    app_intake_retrieve,
    app_intake_description_versions,
    app_search_issues,
    app_global_search,
    app_global_search_intake,
    app_entity_search,
    app_entity_search_project,
    app_workspace_view_issues,
    app_user_profile_issues,
    app_user_profile_counts,
    v1_issue_list,
    v1_issue_detail,
    v1_issue_search,
    v1_relations,
    v1_cycle_issues,
    v1_module_issues,
    v1_intake_list,
    v1_intake_detail,
    export_task,
    asset_project_access,
]


# --- the shared functions on their own ---------------------------------------
# These do not check membership, except visible_issues_q, so an inactive guest
# is not limited by them.


def rule_visible_issues_q(w):
    ids = set(Issue.objects.filter(visible_issues_q(w.user)).values_list("id", flat=True))
    return {label for label, issue in w.issues.items() if issue.id in ids}


def rule_guest_visible_issues_q(w):
    ids = set(Issue.objects.filter(guest_visible_issues_q(w.user.id)).values_list("id", flat=True))
    return {label for label, issue in w.issues.items() if issue.id in ids}


def rule_restricted_guest_hides(w):
    return {
        label
        for label, issue in w.issues.items()
        if not restricted_guest_hides(w.user.id, w.project.id, issue.created_by_id, workspace__slug=w.workspace.slug)
    }


def rule_guest_cannot_view_issue(w):
    return {
        label
        for label, issue in w.issues.items()
        if not guest_cannot_view_issue(w.user.id, issue, workspace__slug=w.workspace.slug)
    }


def rule_issue_hidden_from_user(w):
    return {
        label
        for label, issue in w.issues.items()
        if not issue_hidden_from_user(
            user_id=w.user.id,
            project_id=w.project.id,
            issue_id=issue.id,
            workspace_scope={"workspace_id": w.workspace.id},
        )
    }


def rule_visible_work_item_fields(w):
    return {
        label
        for label, issue in w.issues.items()
        if visible_work_item_fields(
            user_id=w.user.id, workspace=w.workspace, project_id=w.project.id, issue_id=issue.id
        )
    }


RULE_PROBES = [
    rule_guest_visible_issues_q,
    rule_restricted_guest_hides,
    rule_guest_cannot_view_issue,
    rule_issue_hidden_from_user,
    rule_visible_work_item_fields,
]


@pytest.fixture
def world(db, workspace, create_user, request):
    return World(workspace, create_user, request.param)


@pytest.mark.contract
@pytest.mark.parametrize("probe", ENDPOINT_PROBES, ids=lambda p: p.__name__)
@pytest.mark.parametrize("world", CASES, ids=[case[0] for case in CASES], indirect=True)
def test_endpoint_applies_the_rule(world, probe):
    assert probe(world) == world.expected


@pytest.mark.contract
@pytest.mark.parametrize("world", CASES, ids=[case[0] for case in CASES], indirect=True)
def test_visible_issues_q_requires_active_membership(world):
    assert rule_visible_issues_q(world) == world.expected


@pytest.mark.contract
@pytest.mark.parametrize("probe", RULE_PROBES, ids=lambda p: p.__name__)
@pytest.mark.parametrize("world", CASES, ids=[case[0] for case in CASES], indirect=True)
def test_shared_function_applies_the_rule(world, probe):
    assert probe(world) == world.rule_expected


@pytest.mark.contract
@pytest.mark.parametrize("world", CASES, ids=[case[0] for case in CASES], indirect=True)
def test_is_restricted_guest(world):
    restricted = world.rule_expected == OWN
    assert is_restricted_guest(world.user.id, world.project.id, workspace__slug=world.workspace.slug) is restricted


@pytest.mark.contract
@pytest.mark.parametrize("world", [CASES[3]], ids=["restricted_guest"], indirect=True)
def test_restricted_guest_keeps_own_archived_and_draft_work_items(world):
    own = world.issues["own"]
    Issue.objects.filter(pk=own.pk).update(archived_at=timezone.now().date(), is_draft=True)
    assert not issue_hidden_from_user(
        user_id=world.user.id,
        project_id=world.project.id,
        issue_id=own.id,
        workspace_scope={"workspace__slug": world.workspace.slug},
    )


@pytest.mark.contract
@pytest.mark.parametrize("world", [CASES[3]], ids=["restricted_guest"], indirect=True)
def test_missing_work_item_keeps_each_contract(world):
    # issue_hidden_from_user hides a missing work item from a restricted guest;
    # guest_cannot_view_issue leaves a missing one to the caller's 404.
    assert issue_hidden_from_user(
        user_id=world.user.id,
        project_id=world.project.id,
        issue_id=uuid4(),
        workspace_scope={"workspace__slug": world.workspace.slug},
    )
    assert not guest_cannot_view_issue(world.user.id, None, workspace__slug=world.workspace.slug)


@pytest.mark.contract
@pytest.mark.parametrize("world", [CASES[3]], ids=["restricted_guest"], indirect=True)
def test_hidden_work_item_keeps_each_response_code(world):
    foreign = world.issues["foreign"]
    app, v1 = world.app_client(), world.v1_client()
    assert app.get(f"{world.base}/issues/{foreign.id}/").status_code == 403
    assert (
        app.post(f"{world.base}/issues/{foreign.id}/comments/", {"comment_html": "<p>x</p>"}, format="json").status_code
        == 400
    )
    assert app.get(f"{world.base}/work-items/{foreign.id}/description-versions/").status_code == 403
    assert v1.get(f"{world.v1}/work-items/{foreign.id}/").status_code == 404
