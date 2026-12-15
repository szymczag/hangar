# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The v1 email rule holds for every serializer that renders a user.

Inside a v1 request, a user object carries ``email`` only for an active
workspace member above guest, or for the caller's own record. These tests walk
the ``expand=`` map and every serializer in ``plane.api.serializers`` so that a
user-valued expansion or a new email-bearing serializer cannot slip past it.
"""

import inspect
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rest_framework import serializers

import plane.api.serializers as api_serializers
from plane.api.email_visibility import member_email_scope
from plane.api.serializers import (
    ProjectMemberLiteAPISerializer,
    UserLiteSerializer,
    WorkspaceMemberLiteAPISerializer,
)
from plane.api.serializers.base import expansion_map
from plane.api.serializers.invite import WorkspaceInviteSerializer
from plane.db.models import User, WorkspaceMember

GUEST, MEMBER = 5, 15

# Serializers with an email field. Each user-rendering one applies the rule;
# invitations hold the invitee's address and are served to workspace admins.
EMAIL_SERIALIZERS = {
    UserLiteSerializer,
    WorkspaceMemberLiteAPISerializer,
    ProjectMemberLiteAPISerializer,
    WorkspaceInviteSerializer,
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

    def test_outside_a_v1_request_rendering_is_unchanged(self, workspace):
        other = _user(workspace, GUEST)
        assert UserLiteSerializer(other).data["email"] == other.email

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

    def test_every_email_bearing_serializer_is_accounted_for(self):
        found = set()
        for _, cls in inspect.getmembers(api_serializers, inspect.isclass):
            if not issubclass(cls, serializers.Serializer) or inspect.isabstract(cls):
                continue
            if not hasattr(getattr(cls, "Meta", None), "model"):
                continue
            if "email" in cls().fields:
                found.add(cls)
            for nested in _nested_serializers(cls()):
                if "email" in nested.fields:
                    found.add(type(nested))
        assert found == EMAIL_SERIALIZERS
