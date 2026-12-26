# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from datetime import timedelta

# Django imports
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone

# Third party modules
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

# Module imports
from plane.utils.constant_time import secret_equals
from plane.app.permissions.workspace_invite import ADMIN, WorkspaceInvitePermission
from plane.app.serializers import (
    WorkSpaceMemberInviteSerializer,
    WorkSpaceMemberInvitePublicSerializer,
    WorkSpaceMemberSerializer,
)
from plane.app.views.base import BaseAPIView
from plane.authentication.services.invitations import (
    INVITATION_LIFETIME,
    InvitationsPending,
    create_workspace_invitations,
    is_unanswered,
    pending_invitations,
    renew_invitation,
)
from plane.authentication.utils.sso_domain_policy import (
    invitation_policy_snapshot,
    invitation_rejection_reason,
)
from plane.authentication.utils.workspace_project_join import can_claim_invites_by_email
from plane.bgtasks.workspace_invitation_task import workspace_invitation
from plane.db.models import Profile, Workspace, WorkspaceMember, WorkspaceMemberInvite
from plane.utils.cache import invalidate_cache, invalidate_cache_directly
from plane.utils.host import base_host
from plane.utils.invite_payload import normalized_invite_entries
from .. import BaseViewSet

# How long one invitation waits before it can be emailed again.
RESEND_COOLDOWN = timedelta(minutes=1)


class InvitationResendThrottle(UserRateThrottle):
    """How many invitations one person may resend, whichever they are."""

    rate = "60/hour"
    scope = "invitation_resend"


class WorkspaceInvitationPolicyEndpoint(BaseAPIView):
    """What the invite dialog needs to refuse an address before submitting.

    Carries the permission the create endpoint carries, so exactly those who
    can write an invitation can read the rules it will be judged by: admins,
    and members only where the instance lets them invite. Nobody learns a
    pinned domain here who could not read it off a rejected invitation.
    """

    permission_classes = [WorkspaceInvitePermission]

    def get(self, request, slug):
        return Response(invitation_policy_snapshot(), status=status.HTTP_200_OK)


class WorkspaceInvitationsViewset(BaseViewSet):
    """Endpoint for creating, listing and  deleting workspaces"""

    serializer_class = WorkSpaceMemberInviteSerializer
    model = WorkspaceMemberInvite

    # Fork (see FORK.md): admins, or members where ALLOW_MEMBERS_TO_INVITE is on
    # and then only for the invitations they sent. WorkSpaceAdminPermission,
    # used before, admits every member.
    permission_classes = [WorkspaceInvitePermission]

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .filter(workspace__slug=self.kwargs.get("slug"))
            .select_related("workspace", "workspace__owner", "created_by")
        )
        # Fork (see FORK.md): a member who may invite sees only the invitations
        # they sent — each carries a join link — and an invitation someone else
        # sent answers 404 on read, change and withdraw alike. Admins see all.
        if not WorkspaceMember.objects.filter(
            workspace__slug=self.kwargs.get("slug"),
            member=self.request.user,
            role=ADMIN,
            is_active=True,
        ).exists():
            queryset = queryset.filter(created_by=self.request.user)
        return self.filter_queryset(queryset)

    def create(self, request, slug):
        emails = request.data.get("emails", [])
        # Check if email is provided
        if not emails:
            return Response({"error": "Emails are required"}, status=status.HTTP_400_BAD_REQUEST)
        emails = normalized_invite_entries(emails)
        if emails is None:
            return Response(
                {"error": "Emails must be a list of objects with an email and a workspace role"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # check for role level of the requesting user
        requesting_user = WorkspaceMember.objects.get(workspace__slug=slug, member=request.user, is_active=True)

        # Check if any invited user has an higher role
        if len([email for email in emails if email["role"] > requesting_user.role]):
            return Response(
                {"error": "You cannot invite a user with higher role"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Addresses are stored and compared in lower case.
        emails = [{**email, "email": email["email"].strip().lower()} for email in emails]
        addresses = [email["email"] for email in emails]
        if len(set(addresses)) != len(addresses):
            return Response(
                {"error": "Each email address can be invited only once"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Get the workspace object
        workspace = Workspace.objects.get(slug=slug)

        # Check if user is already a member of workspace
        workspace_members = WorkspaceMember.objects.filter(
            workspace_id=workspace.id,
            member__email__in=addresses,
            is_active=True,
        ).select_related("member", "member__avatar_asset")

        if workspace_members:
            return Response(
                {
                    "error": "Some users are already member of workspace",
                    "workspace_users": WorkSpaceMemberSerializer(workspace_members, many=True).data,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        for address in addresses:
            try:
                validate_email(address)
            except ValidationError:
                return Response(
                    {"error": f"Invalid email - {address}. A valid email address is required to send the invite"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            # The domain policy is enforced at sign-in, so without this an
            # address it will refuse can still be invited: the row is
            # written and an outsider is emailed the workspace name.
            rejection = invitation_rejection_reason(address)
            if rejection:
                return Response({"error": rejection}, status=status.HTTP_400_BAD_REQUEST)

        # Fork (see FORK.md): all or none, and never "sent" for an address whose
        # existing invitation kept the new one from being written.
        try:
            workspace_invitations = create_workspace_invitations(workspace, emails, request.user)
        except InvitationsPending as exc:
            return Response(
                {
                    "error": f"Already invited: {', '.join(exc.emails)}. Its sender or an admin can resend it",
                    "emails": exc.emails,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except IntegrityError:
            return Response(
                {"error": "Some of these addresses were just invited by someone else"},
                status=status.HTTP_409_CONFLICT,
            )

        # Send invitations
        for invitation in workspace_invitations:
            self._send(invitation, workspace)

        return Response({"message": "Emails sent successfully"}, status=status.HTTP_200_OK)

    def _send(self, invitation, workspace):
        workspace_invitation.delay(
            invitation.email,
            workspace.id,
            invitation.token,
            base_host(request=self.request, is_app=True),
            self.request.user.email,
        )

    def resend(self, request, slug, pk):
        """Renew an unanswered invitation, expired or not, and email the new link."""
        # Asked here so that the answer carries a reason the panel can show.
        if not InvitationResendThrottle().allow_request(request, self):
            return Response(
                {"error": "You have resent too many invitations. Try again later"},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        now = timezone.now()
        with transaction.atomic():
            # ``of``: the queryset joins the nullable sender, which cannot be locked.
            invitation = self.get_queryset().select_for_update(of=("self",)).get(pk=pk)
            # A member may resend only an invitation they sent.
            self.check_object_permissions(request, invitation)

            if not is_unanswered(invitation):
                return Response(
                    {"error": "This invitation was already answered. Send a new one instead"},
                    status=status.HTTP_409_CONFLICT,
                )

            # The rules of create(), asked again: any of them may have changed.
            requesting_user = WorkspaceMember.objects.get(workspace__slug=slug, member=request.user, is_active=True)
            if invitation.role > requesting_user.role:
                return Response(
                    {"error": "You cannot invite a user with higher role"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if WorkspaceMember.objects.filter(
                workspace_id=invitation.workspace_id, member__email__iexact=invitation.email, is_active=True
            ).exists():
                return Response(
                    {"error": "This person is already a member of the workspace"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            rejection = invitation_rejection_reason(invitation.email)
            if rejection:
                return Response({"error": rejection}, status=status.HTTP_400_BAD_REQUEST)

            # Every send sets the expiry, so the expiry tells when the last one was.
            if invitation.expires_at and invitation.expires_at - INVITATION_LIFETIME > now - RESEND_COOLDOWN:
                return Response(
                    {"error": "This invitation was sent less than a minute ago"},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            renew_invitation(invitation, now)

        self._send(invitation, invitation.workspace)
        return Response(WorkSpaceMemberInviteSerializer(invitation).data, status=status.HTTP_200_OK)

    @transaction.atomic
    def partial_update(self, request, slug, pk):
        # Locked: saving a stale copy would undo an acceptance made meanwhile.
        workspace_member_invite = self.get_queryset().select_for_update(of=("self",)).get(pk=pk)
        # A member may change only an invitation they sent.
        self.check_object_permissions(request, workspace_member_invite)

        # SECURITY: only ``role`` is writable, capped at the requester's own role as in create().
        if not isinstance(request.data, dict) or set(request.data) != {"role"}:
            return Response(
                {"error": "Only the role of an invitation can be updated"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = WorkSpaceMemberInviteSerializer(workspace_member_invite, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        requesting_user = WorkspaceMember.objects.get(workspace__slug=slug, member=request.user, is_active=True)
        if serializer.validated_data["role"] > requesting_user.role:
            return Response(
                {"error": "You cannot invite a user with higher role"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def destroy(self, request, slug, pk):
        workspace_member_invite = self.get_queryset().get(pk=pk)
        # A member may withdraw only an invitation they sent.
        self.check_object_permissions(request, workspace_member_invite)
        workspace_member_invite.revoked_at = timezone.now()
        workspace_member_invite.save(update_fields=["revoked_at", "updated_at"])
        workspace_member_invite.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkspaceJoinEndpoint(BaseAPIView):
    permission_classes = [AllowAny]
    """Invitation response endpoint the user can respond to the invitation"""

    @invalidate_cache(path="/api/workspaces/", user=False)
    @invalidate_cache(path="/api/users/me/workspaces/", multiple=True)
    @invalidate_cache(
        path="/api/workspaces/:slug/members/",
        user=False,
        multiple=True,
        url_params=True,
    )
    @invalidate_cache(path="/api/users/me/settings/", multiple=True)
    def post(self, request, slug, pk):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Authentication required to accept workspace invitation"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        now = timezone.now()
        accepted = request.data.get("accepted") is True
        with transaction.atomic():
            workspace_invite = WorkspaceMemberInvite.objects.select_for_update().get(
                pk=pk,
                workspace__slug=slug,
            )
            token = str(request.data.get("token", ""))
            if not token or not secret_equals(token, workspace_invite.token):
                return Response(
                    {"error": "You do not have permission to join the workspace"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if request.user.email.casefold() != workspace_invite.email.casefold():
                return Response(
                    {"error": "You do not have permission to accept this invitation"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if (
                workspace_invite.responded_at is not None
                or workspace_invite.revoked_at is not None
                or workspace_invite.consumed_at is not None
                or workspace_invite.expires_at is None
                or workspace_invite.expires_at <= now
            ):
                return Response(
                    {"error": "This invitation is no longer active"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            workspace_invite.accepted = accepted
            workspace_invite.responded_at = now
            if not accepted:
                workspace_invite.revoked_at = now
                workspace_invite.save(update_fields=["accepted", "responded_at", "revoked_at", "updated_at"])
                return Response(
                    {"message": "Workspace Invitation was not accepted"},
                    status=status.HTTP_200_OK,
                )

            workspace_member = WorkspaceMember.objects.filter(
                workspace=workspace_invite.workspace,
                member=request.user,
            ).first()
            if workspace_member is not None:
                # Somebody already in the workspace keeps the role they have.
                if not workspace_member.is_active:
                    workspace_member.is_active = True
                    workspace_member.role = workspace_invite.role
                    workspace_member.save(update_fields=["is_active", "role", "updated_at"])
            else:
                WorkspaceMember.objects.create(
                    workspace=workspace_invite.workspace,
                    member=request.user,
                    role=workspace_invite.role,
                )

            Profile.objects.update_or_create(
                user=request.user,
                defaults={"last_workspace_id": workspace_invite.workspace.id},
            )
            workspace_invite.consumed_at = now
            workspace_invite.deleted_at = now
            workspace_invite.save(update_fields=["accepted", "responded_at", "consumed_at", "deleted_at", "updated_at"])

        return Response(
            {"message": "Workspace Invitation Accepted"},
            status=status.HTTP_200_OK,
        )

    def get(self, request, slug, pk):
        workspace_invitation = WorkspaceMemberInvite.objects.get(workspace__slug=slug, pk=pk)
        # Use the public serializer that omits the token and invite_link fields so
        # that an unauthenticated caller cannot retrieve the acceptance token
        # (GHSA-86mg-259g-pwgg / GHSA-gf48-p6jp-cwc4).
        serializer = WorkSpaceMemberInvitePublicSerializer(workspace_invitation)
        return Response(serializer.data, status=status.HTTP_200_OK)


class UserWorkspaceInvitationsViewSet(BaseViewSet):
    serializer_class = WorkSpaceMemberInviteSerializer
    model = WorkspaceMemberInvite

    def get_queryset(self):
        # Only what can still be accepted is offered.
        return self.filter_queryset(pending_invitations(self.request.user.email).select_related("workspace"))

    def list(self, request):
        # Self-service route with no `slug`, so the role decorators do not
        # apply. Authorization is the `email=request.user.email` filter in
        # get_queryset() above, as for create() below: callers see only
        # invitations addressed to their own email. Neither action asks for
        # the emailed invite token, so both require a verified email, and the
        # list never returns the token.
        if not can_claim_invites_by_email(request.user):
            return Response([], status=status.HTTP_200_OK)
        serializer = WorkSpaceMemberInvitePublicSerializer(self.get_queryset(), many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @invalidate_cache(path="/api/workspaces/", user=False)
    @invalidate_cache(path="/api/users/me/workspaces/", multiple=True)
    def create(self, request):
        if not can_claim_invites_by_email(request.user):
            return Response(
                {"error": "Verify your email to accept workspace invitations"},
                status=status.HTTP_403_FORBIDDEN,
            )

        invitations = request.data.get("invitations", [])
        if not invitations:
            return Response({"error": "Invitations are required"}, status=status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        with transaction.atomic():
            workspace_invitations = list(
                WorkspaceMemberInvite.objects.select_for_update()
                .filter(
                    pk__in=invitations,
                    email__iexact=request.user.email,
                    responded_at__isnull=True,
                    revoked_at__isnull=True,
                    consumed_at__isnull=True,
                    deleted_at__isnull=True,
                    expires_at__gt=now,
                )
                .select_related("workspace")
                .order_by("-created_at")
            )
            if len(workspace_invitations) != len(set(invitations)):
                return Response(
                    {"error": "One or more invitations are no longer active"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            for invitation in workspace_invitations:
                workspace_member, created = WorkspaceMember.objects.get_or_create(
                    workspace_id=invitation.workspace_id,
                    member=request.user,
                    defaults={"is_active": True, "role": invitation.role},
                )
                if not created and not workspace_member.is_active:
                    workspace_member.is_active = True
                    workspace_member.role = invitation.role
                    workspace_member.save(update_fields=["is_active", "role", "updated_at"])
                cache_kwargs = {
                    "path": f"/api/workspaces/{invitation.workspace.slug}/members/",
                    "user": False,
                    "request": request,
                    "multiple": True,
                }
                transaction.on_commit(lambda kwargs=cache_kwargs: invalidate_cache_directly(**kwargs))

            WorkspaceMemberInvite.objects.filter(pk__in=[invite.pk for invite in workspace_invitations]).update(
                accepted=True,
                responded_at=now,
                consumed_at=now,
                deleted_at=now,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)
