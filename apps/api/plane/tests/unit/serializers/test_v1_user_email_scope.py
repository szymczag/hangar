# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The v1 email rule holds for every serializer field that holds an address.

Inside a v1 request, an email address is rendered only for an active workspace
member above guest, or when it is the caller's own. With no scope, only the
current user's own address is rendered, and with no current user none is. A
trusted scope, opened by webhook delivery, renders every address.

These tests walk the ``expand=`` map and every serializer in
``plane.api.serializers`` so that a user-valued expansion or a new field
holding an address cannot slip past the rule.
"""

import inspect
from types import SimpleNamespace
from uuid import uuid4

import pytest
from crum import impersonate
from rest_framework import serializers

import plane.api.serializers as api_serializers
from plane.api.email_visibility import member_email_scope, trusted_email_scope
from plane.api.serializers import (
    IntakeIssueSerializer,
    IntakeIssueUpdateSerializer,
    ProjectMemberLiteAPISerializer,
    UserLiteSerializer,
    WorkspaceMemberLiteAPISerializer,
)
from plane.api.serializers.base import BaseSerializer, expansion_map
from plane.api.serializers.invite import WorkspaceInviteSerializer
from plane.bgtasks.webhook_task import get_model_data
from plane.db.models import (
    Intake,
    IntakeIssue,
    Issue,
    IssueAssignee,
    Project,
    State,
    User,
    WorkspaceMember,
    WorkspaceMemberInvite,
)

GUEST, MEMBER = 5, 15

# Every serializer field whose name contains "email", by serializer. Each class
# is a v1 BaseSerializer, which applies the rule to all of them.
EMAIL_FIELDS = {
    (UserLiteSerializer, "email"),
    (WorkspaceMemberLiteAPISerializer, "email"),
    (ProjectMemberLiteAPISerializer, "email"),
    (WorkspaceInviteSerializer, "email"),
    (IntakeIssueSerializer, "source_email"),
    (IntakeIssueUpdateSerializer, "source_email"),
}


def _user(workspace, role):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"scope-{uid}@plane.so", username=f"scope_{uid}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    return user


def _scope(caller, slug):
    return member_email_scope(SimpleNamespace(request=SimpleNamespace(user=caller)), slug)


def _user_expansions():
    return {key: cls for key, cls in expansion_map().items() if cls.Meta.model is User}


def _nested_serializers(serializer, seen=None):
    """Every nested serializer reachable through declared fields."""
    seen = set() if seen is None else seen
    for field in serializer.fields.values():
        nested = field.child if isinstance(field, serializers.ListSerializer) else field
        if isinstance(nested, serializers.BaseSerializer) and type(nested) not in seen:
            seen.add(type(nested))
            yield nested
            yield from _nested_serializers(nested, seen)


def _api_serializers():
    for _, cls in inspect.getmembers(api_serializers, inspect.isclass):
        if issubclass(cls, serializers.Serializer) and hasattr(getattr(cls, "Meta", None), "model"):
            yield cls()


@pytest.fixture
def intake_issue(workspace, create_user):
    project = Project.objects.create(name="Intake", identifier="INT", workspace=workspace, intake_view=True)
    state = State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    issue = Issue.objects.create(name="Reported", workspace=workspace, project=project, state=state)
    intake = Intake.objects.create(name="Intake", project=project, workspace=workspace, is_default=True)
    return IntakeIssue.objects.create(
        intake=intake, issue=issue, project=project, workspace=workspace, source_email="reporter@example.com"
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestV1UserEmailScope:
    def test_expansion_map_has_user_valued_entries(self):
        assert {
            "user",
            "default_assignee",
            "project_lead",
            "created_by",
            "updated_by",
            "actor",
            "owned_by",
            "members",
        } <= set(_user_expansions())

    def test_every_user_expansion_hides_email_from_guest(self, workspace):
        guest = _user(workspace, GUEST)
        other = _user(workspace, MEMBER)
        with _scope(guest, workspace.slug):
            for key, cls in _user_expansions().items():
                assert "email" not in cls(other).data, key
                assert cls(guest).data["email"] == guest.email, key

    def test_every_user_expansion_shows_email_to_member(self, workspace, create_user):
        member = _user(workspace, MEMBER)
        guest = _user(workspace, GUEST)
        with _scope(member, workspace.slug):
            for key, cls in _user_expansions().items():
                assert cls(guest).data["email"] == guest.email, key
                assert cls(create_user).data["email"] == create_user.email, key

    def test_inactive_member_and_other_workspace_get_no_email(self, workspace, create_user):
        removed = _user(workspace, MEMBER)
        WorkspaceMember.objects.filter(member=removed).update(is_active=False)
        with _scope(removed, workspace.slug):
            assert "email" not in UserLiteSerializer(create_user).data
        with _scope(create_user, "another-workspace"):
            assert "email" not in UserLiteSerializer(removed).data

    def test_route_without_workspace_shows_only_own_email(self, workspace, create_user):
        other = _user(workspace, MEMBER)
        with _scope(create_user, None):
            assert UserLiteSerializer(create_user).data["email"] == create_user.email
            assert "email" not in UserLiteSerializer(other).data

    def test_no_scope_and_no_user_hides_every_email(self, workspace, create_user):
        other = _user(workspace, GUEST)
        assert "email" not in UserLiteSerializer(other).data
        assert "email" not in UserLiteSerializer(create_user).data

    def test_no_scope_shows_only_the_current_users_own_email(self, workspace, create_user):
        other = _user(workspace, GUEST)
        with impersonate(create_user):
            assert UserLiteSerializer(create_user).data["email"] == create_user.email
            assert "email" not in UserLiteSerializer(other).data

    def test_trusted_scope_shows_every_email(self, workspace):
        other = _user(workspace, GUEST)
        with trusted_email_scope():
            assert UserLiteSerializer(other).data["email"] == other.email

    def test_webhook_payload_includes_member_emails(self, workspace, create_user, intake_issue):
        assignee = _user(workspace, GUEST)
        issue = intake_issue.issue
        IssueAssignee.objects.create(issue=issue, assignee=assignee, project=issue.project, workspace=workspace)

        assert get_model_data(event="user", event_id=assignee.id)["email"] == assignee.email
        issue_data = get_model_data(event="issue", event_id=issue.id)
        assert [user["email"] for user in issue_data["assignees"]] == [assignee.email]
        assert get_model_data(event="intake_issue", event_id=intake_issue.id)["source_email"] == "reporter@example.com"

    def test_non_user_expansions_render_users_only_through_user_lite(self):
        for key, cls in expansion_map().items():
            if cls.Meta.model is User:
                continue
            serializer = cls()
            assert "email" not in serializer.fields, key
            for nested in _nested_serializers(serializer):
                if getattr(getattr(nested, "Meta", None), "model", None) is User:
                    assert isinstance(nested, UserLiteSerializer), (key, type(nested))

    def test_member_lite_serializers_apply_the_rule(self, workspace, create_user):
        guest = _user(workspace, GUEST)
        membership = WorkspaceMember.objects.get(workspace=workspace, member=create_user)
        own = WorkspaceMember.objects.get(workspace=workspace, member=guest)
        with _scope(guest, workspace.slug):
            assert "email" not in WorkspaceMemberLiteAPISerializer(membership).data
            assert WorkspaceMemberLiteAPISerializer(own).data["email"] == guest.email
        with _scope(create_user, workspace.slug):
            assert WorkspaceMemberLiteAPISerializer(own).data["email"] == guest.email

    def test_intake_source_email_follows_the_rule(self, workspace, create_user, intake_issue):
        guest = _user(workspace, GUEST)
        with _scope(guest, workspace.slug):
            assert "source_email" not in IntakeIssueSerializer(intake_issue).data
        with _scope(create_user, workspace.slug):
            assert IntakeIssueSerializer(intake_issue).data["source_email"] == "reporter@example.com"
        reporter = _user(workspace, GUEST)
        intake_issue.source_email = reporter.email.upper()
        with _scope(reporter, workspace.slug):
            assert IntakeIssueSerializer(intake_issue).data["source_email"] == reporter.email.upper()

    def test_invite_email_follows_the_rule(self, workspace, create_user):
        invite = WorkspaceMemberInvite.objects.create(workspace=workspace, email="invitee@example.com", token="t")
        guest = _user(workspace, GUEST)
        with _scope(guest, workspace.slug):
            assert "email" not in WorkspaceInviteSerializer(invite).data
        with _scope(create_user, workspace.slug):
            assert WorkspaceInviteSerializer(invite).data["email"] == "invitee@example.com"

    def test_every_email_field_is_accounted_for(self):
        found = set()
        for serializer in _api_serializers():
            for candidate in [serializer, *_nested_serializers(serializer)]:
                for name in candidate.fields:
                    if "email" in name.lower():
                        found.add((type(candidate), name))
                        assert isinstance(candidate, BaseSerializer), type(candidate)
        assert found == EMAIL_FIELDS

    def test_non_string_email_key_never_raises(self, workspace, create_user):
        class FlagSerializer(BaseSerializer):
            is_email_verified = serializers.SerializerMethodField()
            email_count = serializers.SerializerMethodField()

            def get_is_email_verified(self, obj):
                return True

            def get_email_count(self, obj):
                return 1

            class Meta:
                model = User
                fields = ["id", "is_email_verified", "email_count"]

        guest = _user(workspace, GUEST)
        with _scope(guest, workspace.slug):
            data = FlagSerializer(create_user).data
            assert "is_email_verified" not in data and "email_count" not in data
        with _scope(create_user, workspace.slug):
            data = FlagSerializer(guest).data
            assert data["is_email_verified"] is True and data["email_count"] == 1
        with impersonate(create_user):
            assert "is_email_verified" not in FlagSerializer(create_user).data
        assert "is_email_verified" not in FlagSerializer(create_user).data
