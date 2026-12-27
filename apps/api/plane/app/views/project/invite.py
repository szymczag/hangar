# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models.functions import Lower
from django.utils import timezone

# Third Party imports
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny

# Module imports
from .base import BaseViewSet, BaseAPIView
from plane.app.serializers import (
    ProjectMemberInviteSerializer,
    ProjectMemberInvitePublicSerializer,
)
from plane.app.permissions import allow_permission, has_project_role, ROLE
from plane.app.permissions.workspace_invite import can_invite_to_workspace
from plane.db.models import (
    ProjectMember,
    Workspace,
    ProjectMemberInvite,
    WorkspaceMember,
    Project,
    ProjectUserProperty,
)
from plane.db.models.project import ProjectNetwork
from plane.authentication.services.invitations import new_invitation_token, project_invitation_expires_at
from plane.authentication.utils.sso_domain_policy import invitation_rejection_reason
from plane.bgtasks.project_invitation_task import project_invitation
from plane.utils.constant_time import secret_equals
from plane.utils.host import base_host
from plane.utils.invite_payload import normalized_invite_entries


# Who may invite to a project and manage its invitations.
INVITING_ROLES = [ROLE.ADMIN]


def _sender_may_invite(sender, slug, project_id, *, outsider):
    """Whether whoever sent an invitation could send it today: the rules of create()."""
    if sender is None or not sender.is_active:
        return False
    if not has_project_role(sender, slug, project_id, [role.value for role in INVITING_ROLES]):
        return False
    return not outsider or can_invite_to_workspace(sender, slug)


class ProjectInvitationsViewset(BaseViewSet):
    serializer_class = ProjectMemberInviteSerializer
    model = ProjectMemberInvite

    search_fields = []

    def get_queryset(self):
        return self.filter_queryset(
            super()
            .get_queryset()
            .filter(workspace__slug=self.kwargs.get("slug"))
            .filter(project_id=self.kwargs.get("project_id"))
            .select_related("project")
            .select_related("workspace", "workspace__owner")
        )

    # Every invitation action (list/retrieve/destroy, like create) is limited to
    # project admins.
    @allow_permission(INVITING_ROLES)
    def list(self, request, slug, project_id):
        return super().list(request)

    @allow_permission(INVITING_ROLES)
    def retrieve(self, request, slug, project_id, pk):
        return super().retrieve(request)

    @allow_permission(INVITING_ROLES)
    def destroy(self, request, slug, project_id, pk):
        return super().destroy(request)

    @allow_permission(INVITING_ROLES)
    def create(self, request, slug, project_id):
        emails = request.data.get("emails", [])

        # Check if email is provided
        if not emails:
            return Response({"error": "Emails are required"}, status=status.HTTP_400_BAD_REQUEST)
        emails = normalized_invite_entries(emails)
        if emails is None:
            return Response(
                {"error": "Emails must be a list of objects with an email and a role"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Addresses are stored and compared in lower case.
        emails = [{**email, "email": email["email"].strip().lower()} for email in emails]
        addresses = [email["email"] for email in emails]
        # Before any query: the database refuses some of what this does, such as a NUL character.
        for address in addresses:
            try:
                validate_email(address)
            except ValidationError:
                return Response(
                    {"error": f"Invalid email - {address}. A valid email address is required to send the invite"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        if len(set(addresses)) != len(addresses):
            return Response(
                {"error": "Each email address can be invited only once"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        workspace_roles = dict(
            WorkspaceMember.objects.filter(workspace__slug=slug, is_active=True)
            .annotate(address=Lower("member__email"))
            .filter(address__in=addresses)
            .values_list("address", "role")
        )

        # Fork (see FORK.md): accepting adds somebody new to the workspace, so
        # inviting them takes the right to do that. The answer is the same with
        # and without an account, and names nobody.
        if any(address not in workspace_roles for address in addresses) and not can_invite_to_workspace(
            request.user, slug
        ):
            return Response(
                {
                    "error": "You can invite only active members of this workspace. "
                    "Inviting anybody else requires permission to invite people to the workspace."
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # A member's role changes on the member list. An invitation they kept would
        # bring back what a later change or removal took away.
        if (
            ProjectMember.objects.filter(project_id=project_id, workspace__slug=slug, is_active=True)
            .annotate(address=Lower("member__email"))
            .filter(address__in=addresses)
            .exists()
        ):
            return Response(
                {"error": "One or more of these addresses belong to people who are already members of this project"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        for email in emails:
            # None for somebody new, whom the check below then skips.
            workspace_role = workspace_roles.get(email["email"])

            invited_role = email["role"]

            # Guests and admins hold the same role in every project of the
            # workspace, so a project invite may not move them off it.
            if workspace_role in [ROLE.GUEST.value, ROLE.ADMIN.value] and workspace_role != invited_role:
                return Response(
                    {"error": "You cannot invite a user with different role than workspace role"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        workspace = Workspace.objects.get(slug=slug)

        project_invitations = []
        for email in emails:
            rejection = invitation_rejection_reason(email["email"])
            if rejection:
                return Response({"error": rejection}, status=status.HTTP_400_BAD_REQUEST)
            project_invitations.append(
                ProjectMemberInvite(
                    email=email["email"],
                    project_id=project_id,
                    workspace_id=workspace.id,
                    token=new_invitation_token(),
                    role=email["role"],
                    created_by=request.user,
                )
            )

        # Create workspace member invite
        project_invitations = ProjectMemberInvite.objects.bulk_create(
            project_invitations, batch_size=10, ignore_conflicts=True
        )
        current_site = base_host(request=request, is_app=True)

        # Send invitations. The task is `project_invitation`, singular: calling
        # `project_invitations` reached the local list built above, so no
        # invitation email was ever queued and the endpoint answered 500.
        for invitation in project_invitations:
            project_invitation.delay(
                invitation.email,
                project_id,
                invitation.token,
                current_site,
                request.user.email,
            )

        return Response({"message": "Email sent successfully"}, status=status.HTTP_200_OK)


class UserProjectInvitationsViewset(BaseViewSet):
    serializer_class = ProjectMemberInviteSerializer
    model = ProjectMemberInvite

    def get_queryset(self):
        return self.filter_queryset(
            super()
            .get_queryset()
            .filter(email=self.request.user.email)
            .select_related("workspace", "workspace__owner", "project")
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], level="WORKSPACE")
    def create(self, request, slug):
        project_ids = request.data.get("project_ids", [])

        # Get the workspace user role
        workspace_member = WorkspaceMember.objects.get(member=request.user, workspace__slug=slug, is_active=True)

        # Get all the projects
        projects = Project.objects.filter(id__in=project_ids, workspace__slug=slug).only("id", "network")
        # Check if user has permission to join each project
        for project in projects:
            if project.network == ProjectNetwork.SECRET.value and workspace_member.role != ROLE.ADMIN.value:
                return Response(
                    {"error": "Only workspace admins can join private project"},
                    status=status.HTTP_403_FORBIDDEN,
                )

        workspace_role = workspace_member.role
        workspace = workspace_member.workspace

        # Membership writes use only the project IDs validated above: projects in
        # this workspace that passed the network check.
        validated_project_ids = [str(p.id) for p in projects]

        # If the user was already part of the project, reactivate them with the
        # same role a new joiner gets; a previous project role is not restored.
        _ = ProjectMember.objects.filter(
            workspace__slug=slug, project_id__in=validated_project_ids, member=request.user, is_active=False
        ).update(is_active=True, role=workspace_role, updated_by=request.user, updated_at=timezone.now())

        ProjectMember.objects.bulk_create(
            [
                ProjectMember(
                    project_id=project_id,
                    member=request.user,
                    role=workspace_role,
                    workspace=workspace,
                    created_by=request.user,
                )
                for project_id in validated_project_ids
            ],
            ignore_conflicts=True,
        )

        ProjectUserProperty.objects.bulk_create(
            [
                ProjectUserProperty(
                    project_id=project_id,
                    user=request.user,
                    workspace=workspace,
                    created_by=request.user,
                )
                for project_id in validated_project_ids
            ],
            ignore_conflicts=True,
        )

        return Response({"message": "Projects joined successfully"}, status=status.HTTP_201_CREATED)


class ProjectJoinEndpoint(BaseAPIView):
    permission_classes = [AllowAny]

    def _invitations(self):
        # The default manager hides a deleted invitation, not one to a deleted
        # project or workspace. An archived project answers 404 like its detail
        # endpoint; the invitation works again once the project is restored.
        return ProjectMemberInvite.objects.filter(
            workspace__deleted_at__isnull=True,
            project__deleted_at__isnull=True,
            project__archived_at__isnull=True,
        )

    @transaction.atomic
    def post(self, request, slug, project_id, pk):
        # Locked: the answer and the memberships are written together, once.
        project_invite = (
            self._invitations().select_for_update(of=("self",)).get(pk=pk, project_id=project_id, workspace__slug=slug)
        )

        # Validate the token to verify the user received the invitation email
        if not secret_equals(request.data.get("token"), project_invite.token):
            return Response(
                {"error": "You do not have permission to join the project"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Require an authenticated session — the accepting user must be the
        # person who was invited.
        if not request.user.is_authenticated:
            return Response(
                {"error": "Authentication required to accept project invitation"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        if request.user.email.lower() != project_invite.email.lower():
            return Response(
                {"error": "You do not have permission to accept this invitation"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if project_invite.responded_at is None:
            if project_invitation_expires_at(project_invite) <= timezone.now():
                return Response(
                    {"error": "This invitation has expired"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            accepted = request.data.get("accepted", False)
            if not isinstance(accepted, bool):
                return Response(
                    {"error": "`accepted` must be a boolean"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            # Use the authenticated user directly — they've already been
            # validated as the invite recipient above.
            user = request.user

            # Check if user is a part of workspace
            # Locked before the project membership, like where a role changes or a
            # membership ends: the role read here holds until this commits.
            workspace_member = (
                WorkspaceMember.objects.select_for_update()
                .filter(workspace_id=project_invite.workspace_id, member=user)
                .first()
            )

            # Fork (see FORK.md): a project invitation does not undo a removal
            # from the workspace; only a workspace invitation does. Refused
            # before the answer is recorded, so the invitation is not spent.
            if accepted and workspace_member is not None and not workspace_member.is_active:
                return Response(
                    {
                        "error": "You need an invitation to the workspace to join this project",
                        "code": "workspace_invitation_required",
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            # Fork (see FORK.md): the rules of create(), asked again. The sender may
            # have lost the right since, and an invitation without a recorded sender
            # proves none.
            if accepted and not _sender_may_invite(
                project_invite.created_by, slug, project_id, outsider=workspace_member is None
            ):
                return Response(
                    {
                        "error": "The person who invited you is not allowed to add you to this project",
                        "code": "sender_cannot_invite",
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            project_invite.accepted = accepted
            project_invite.responded_at = timezone.now()
            project_invite.save()

            if project_invite.accepted:
                # Add him to workspace
                if workspace_member is None:
                    workspace_member = WorkspaceMember.objects.create(
                        workspace_id=project_invite.workspace_id,
                        member=user,
                        role=(15 if project_invite.role >= 15 else project_invite.role),
                    )

                # Guests and admins hold their workspace role in every project. It is
                # read now: it may have changed since the invitation was made.
                role = project_invite.role if workspace_member.role == ROLE.MEMBER.value else workspace_member.role

                # Check if the user was already a member of the invited project
                # then activate the user.  The lookup must be scoped to
                # `project_id` — a workspace-wide lookup reactivates whatever
                # membership the user already had (typically a project they were
                # removed from) and leaves the invited project without a member
                # row (SECUR-234).
                project_member = (
                    ProjectMember.objects.select_for_update()
                    .filter(
                        workspace_id=project_invite.workspace_id,
                        project_id=project_id,
                        member=user,
                    )
                    .first()
                )
                if project_member is None:
                    # Create a Project Member
                    _ = ProjectMember.objects.create(
                        project_id=project_id,
                        member=user,
                        role=role,
                    )
                # An active member keeps the role they have now.
                elif not project_member.is_active:
                    # The stale role on a deactivated row must not survive the rejoin.
                    project_member.is_active = True
                    project_member.role = role
                    project_member.save()

                return Response(
                    {"message": "Project Invitation Accepted"},
                    status=status.HTTP_200_OK,
                )

            return Response(
                {"message": "Project Invitation was not accepted"},
                status=status.HTTP_200_OK,
            )

        return Response(
            {"error": "You have already responded to the invitation request"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    def get(self, request, slug, project_id, pk):
        project_invitation = (
            self._invitations()
            .select_related("project", "workspace")
            .get(workspace__slug=slug, project_id=project_id, pk=pk)
        )
        serializer = ProjectMemberInvitePublicSerializer(project_invitation, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)
