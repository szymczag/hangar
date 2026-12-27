# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import secrets
from datetime import timedelta

from django.db import transaction
from django.db.models.functions import Coalesce, Lower
from django.utils import timezone

from plane.db.models import ProjectMemberInvite, WorkspaceMemberInvite

INVITATION_LIFETIME = timedelta(days=7)


class InvitationsPending(Exception):
    """Some of the addresses already hold an invitation they can still use."""

    def __init__(self, emails):
        super().__init__("Some addresses already have a pending invitation")
        self.emails = emails


def pending_invitations(email, *, now=None):
    """Invitations to ``email`` that can still be accepted: unanswered and not expired."""
    return WorkspaceMemberInvite.objects.filter(
        email__iexact=email,
        accepted=False,
        responded_at__isnull=True,
        revoked_at__isnull=True,
        consumed_at__isnull=True,
        expires_at__gt=now or timezone.now(),
    )


def active_signup_invitations(email, *, for_update=False, now=None):
    """Pending invitations that may authorize one closed-registration signup."""
    queryset = pending_invitations(email, now=now).filter(signup_authorized_at__isnull=True)
    return queryset.select_for_update() if for_update else queryset


def create_workspace_invitations(workspace, entries, sender):
    """Invite every address in ``entries`` or none of them.

    ``entries`` are ``{"email", "role"}`` with distinct lowercase addresses. An
    address holds one invitation per workspace: a pending one raises
    ``InvitationsPending``, and an expired or declined one is retired first.
    The caller sends the emails once this has returned.
    """
    now = timezone.now()
    with transaction.atomic():
        existing = list(
            WorkspaceMemberInvite.objects.select_for_update()
            .annotate(address=Lower("email"))
            .filter(workspace=workspace, address__in=[entry["email"] for entry in entries])
        )
        pending = sorted(invite.address for invite in existing if is_pending(invite, now))
        if pending:
            raise InvitationsPending(pending)

        WorkspaceMemberInvite.objects.filter(pk__in=[invite.pk for invite in existing]).update(
            revoked_at=Coalesce("revoked_at", now), deleted_at=now, updated_at=now
        )
        return WorkspaceMemberInvite.objects.bulk_create(
            [
                WorkspaceMemberInvite(
                    email=entry["email"],
                    workspace=workspace,
                    role=entry["role"],
                    token=new_invitation_token(),
                    expires_at=now + INVITATION_LIFETIME,
                    created_by=sender,
                )
                # One order for every caller: overlapping requests must not wait for each other.
                for entry in sorted(entries, key=lambda entry: entry["email"])
            ]
        )


def is_pending(invite, now):
    return is_unanswered(invite) and invite.expires_at is not None and invite.expires_at > now


def is_unanswered(invite):
    return (
        not invite.accepted and invite.responded_at is None and invite.revoked_at is None and invite.consumed_at is None
    )


def renew_invitation(invite, now):
    """Give a locked, unanswered invitation a new token and a new week. The old link stops working."""
    invite.token = new_invitation_token()
    invite.expires_at = now + INVITATION_LIFETIME
    invite.signup_authorized_at = None
    invite.save(update_fields=["token", "expires_at", "signup_authorized_at", "updated_at", "updated_by"])


def project_invitation_expires_at(invite):
    """A project invitation stores no expiry: it lasts as long as a workspace one, from its creation."""
    return invite.created_at + INVITATION_LIFETIME


def withdraw_project_invitations(user, **scope):
    """Withdraw the user's unanswered project invitations: to one project, a workspace, or all of them.

    Every path that ends a project membership calls this, so that a link sent
    earlier does not undo the removal. So does a change of the account's address,
    after which this would no longer find them.

    Call it before a membership is written. Rows are locked in the order accepting
    takes them: invitation, workspace membership, project membership.
    """
    now = timezone.now()
    return ProjectMemberInvite.objects.filter(email__iexact=user.email, responded_at__isnull=True, **scope).update(
        deleted_at=now, updated_at=now
    )


def new_invitation_token():
    return secrets.token_urlsafe(32)


def accepted_membership_invitations(email, *, for_update=False, now=None):
    """Accepted invitations that may grant membership exactly once."""
    now = now or timezone.now()
    queryset = WorkspaceMemberInvite.objects.filter(
        email__iexact=email,
        accepted=True,
        responded_at__isnull=False,
        revoked_at__isnull=True,
        consumed_at__isnull=True,
        deleted_at__isnull=True,
        expires_at__gt=now,
    )
    return queryset.select_for_update() if for_update else queryset
