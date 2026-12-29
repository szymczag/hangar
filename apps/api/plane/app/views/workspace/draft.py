# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import json

# Django imports
from django.utils import timezone
from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields import ArrayField
from django.db import transaction
from django.db.models import Q, UUIDField, Value, Subquery, OuterRef
from django.db.models.functions import Coalesce
from django.utils.decorators import method_decorator
from django.views.decorators.gzip import gzip_page

# Third Party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import allow_permission, ROLE
from plane.ext.services.workshop_checklist import checklist_report
from plane.utils.file_asset_permissions import bind_embedded_pending_assets
from plane.app.serializers import (
    IssueCreateSerializer,
    DraftIssueCreateSerializer,
    DraftIssueSerializer,
    DraftIssueDetailSerializer,
)
from plane.db.models import (
    Issue,
    DraftIssue,
    CycleIssue,
    ModuleIssue,
    DraftIssueCycle,
    Workspace,
    FileAsset,
    ProjectMember,
    WorkspaceMember,
)
from .. import BaseViewSet
from plane.bgtasks.issue_activities_task import issue_activity
from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.utils.issue_filters import issue_filters
from plane.utils.host import base_host


def can_write_project(user, slug, project_id):
    # Same rule IssueViewSet.create enforces (allow_permission): an active
    # ADMIN/MEMBER of the project, which must belong to the URL workspace, or a
    # workspace ADMIN who is an active member of the project at any role.
    role = (
        ProjectMember.objects.filter(member=user, workspace__slug=slug, project_id=project_id, is_active=True)
        .values_list("role", flat=True)
        .first()
    )
    if role is None:
        return False
    return (
        role in (ROLE.ADMIN.value, ROLE.MEMBER.value)
        or WorkspaceMember.objects.filter(
            member=user, workspace__slug=slug, role=ROLE.ADMIN.value, is_active=True
        ).exists()
    )


class DraftAlreadyMoved(Exception):
    """The draft was deleted (or moved by another request) while this one ran."""


class DraftChanged(Exception):
    """The draft was edited between the checks and the lock (FORK.md row 222)."""


class WorkspaceDraftIssueViewSet(BaseViewSet):
    model = DraftIssue

    def get_queryset(self):
        return (
            DraftIssue.objects.filter(workspace__slug=self.kwargs.get("slug"))
            .select_related("workspace", "project", "state", "parent")
            .prefetch_related("assignees", "labels", "draft_issue_module__module")
            .annotate(
                cycle_id=Subquery(
                    DraftIssueCycle.objects.filter(draft_issue=OuterRef("id"), deleted_at__isnull=True).values(
                        "cycle_id"
                    )[:1]
                )
            )
            .annotate(
                label_ids=Coalesce(
                    ArrayAgg(
                        "labels__id", order_by="labels__id",
                        distinct=True,
                        filter=Q(~Q(labels__id__isnull=True) & (Q(draft_label_issue__deleted_at__isnull=True))),
                    ),
                    Value([], output_field=ArrayField(UUIDField())),
                ),
                assignee_ids=Coalesce(
                    ArrayAgg(
                        "assignees__id", order_by="assignees__id",
                        distinct=True,
                        filter=Q(
                            ~Q(assignees__id__isnull=True)
                            & Q(assignees__member_project__is_active=True)
                            & Q(draft_issue_assignee__deleted_at__isnull=True)
                        ),
                    ),
                    Value([], output_field=ArrayField(UUIDField())),
                ),
                module_ids=Coalesce(
                    ArrayAgg(
                        "draft_issue_module__module_id", order_by="draft_issue_module__module_id",
                        distinct=True,
                        filter=Q(
                            ~Q(draft_issue_module__module_id__isnull=True)
                            & Q(draft_issue_module__module__archived_at__isnull=True)
                            & Q(draft_issue_module__deleted_at__isnull=True)
                        ),
                    ),
                    Value([], output_field=ArrayField(UUIDField())),
                ),
            )
        ).distinct()

    @method_decorator(gzip_page)
    @allow_permission(allowed_roles=[ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST], level="WORKSPACE")
    def list(self, request, slug):
        # Fork (see FORK.md row 340): these select ids of work items, so no draft would ever match (#732)
        for name in ("labels", "assignees", "module", "cycle"):
            if "None" in request.query_params.get(name, "").split(","):
                return Response(
                    {"error": f"Drafts cannot be filtered by {name}=None"}, status=status.HTTP_400_BAD_REQUEST
                )

        filters = issue_filters(request.query_params, "GET")
        issues = self.get_queryset().filter(created_by=request.user).order_by("-created_at")

        issues = issues.filter(**filters)
        # List Paginate
        return self.paginate(
            request=request,
            queryset=(issues),
            on_results=lambda issues: DraftIssueSerializer(issues, many=True).data,
        )

    @allow_permission(allowed_roles=[ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST], level="WORKSPACE")
    def create(self, request, slug):
        workspace = Workspace.objects.get(slug=slug)
        project_id = request.data.get("project_id", None)

        if project_id and not can_write_project(request.user, slug, project_id):
            return Response(
                {"error": "You don't have the required permissions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = DraftIssueCreateSerializer(
            data=request.data,
            context={
                "workspace_id": workspace.id,
                "project_id": project_id,
            },
        )
        if serializer.is_valid():
            serializer.save()
            issue = (
                self.get_queryset()
                .filter(pk=serializer.data.get("id"))
                .values(
                    "id",
                    "name",
                    "state_id",
                    "sort_order",
                    "completed_at",
                    "estimate_point",
                    "priority",
                    "start_date",
                    "target_date",
                    "project_id",
                    "parent_id",
                    "cycle_id",
                    "module_ids",
                    "label_ids",
                    "assignee_ids",
                    "created_at",
                    "updated_at",
                    "created_by",
                    "updated_by",
                    "type_id",
                    "description_html",
                )
                .first()
            )

            return Response(issue, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @allow_permission(
        allowed_roles=[ROLE.ADMIN, ROLE.MEMBER],
        creator=True,
        model=Issue,
        level="WORKSPACE",
    )
    def partial_update(self, request, slug, pk):
        issue = self.get_queryset().filter(pk=pk, created_by=request.user).first()

        if not issue:
            return Response({"error": "Issue not found"}, status=status.HTTP_404_NOT_FOUND)

        project_id = request.data.get("project_id", issue.project_id)

        # The draft stays in its own project; any other supplied project is checked too.
        project_ids = {str(pid) for pid in (issue.project_id, project_id) if pid}
        if any(not can_write_project(request.user, slug, pid) for pid in project_ids):
            return Response(
                {"error": "You don't have the required permissions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = DraftIssueCreateSerializer(
            issue,
            data=request.data,
            partial=True,
            context={
                # Validate related objects against the draft's own project, which a PATCH cannot change.
                "project_id": issue.project_id,
                "cycle_id": request.data.get("cycle_id", "not_provided"),
            },
        )

        if serializer.is_valid():
            serializer.save()

            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @allow_permission(allowed_roles=[ROLE.ADMIN], creator=True, model=Issue, level="WORKSPACE")
    def retrieve(self, request, slug, pk=None):
        issue = self.get_queryset().filter(pk=pk, created_by=request.user).first()

        if not issue:
            return Response(
                {"error": "The required object does not exist."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = DraftIssueDetailSerializer(issue)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @allow_permission(allowed_roles=[ROLE.ADMIN], creator=True, model=DraftIssue, level="WORKSPACE")
    def destroy(self, request, slug, pk=None):
        draft_issue = DraftIssue.objects.get(workspace__slug=slug, pk=pk)
        draft_issue.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @allow_permission(allowed_roles=[ROLE.ADMIN, ROLE.MEMBER], level="WORKSPACE")
    def create_draft_to_issue(self, request, slug, draft_id):
        draft_issue = (
            self.get_queryset()
            .filter(
                pk=draft_id,
                created_by=request.user,
            )
            .first()
        )
        if draft_issue is None:
            return Response(
                {"error": "Draft issue not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not draft_issue.project_id:
            return Response(
                {"error": "Project is required to create an issue."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not can_write_project(request.user, slug, draft_issue.project_id):
            return Response(
                {"error": "You don't have the required permissions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # The cycle and modules must belong to the draft's project (400 otherwise).
        DraftIssueCreateSerializer.check_cycle_and_modules(
            request.data.get("cycle_id"),
            request.data.get("module_ids"),
            draft_issue.project_id,
            draft_issue.workspace_id,
        )

        serializer = IssueCreateSerializer(
            data=request.data,
            context={
                "project_id": draft_issue.project_id,
                "workspace_id": draft_issue.project.workspace_id,
                "default_assignee_id": draft_issue.project.default_assignee_id,
                # Fork (see FORK.md): the dialog's custom property values are
                # written with the work item. can_write_project above is the
                # property-values endpoint's ADMIN/MEMBER rule.
                "property_values_actor": request.user,
                "accepts_checklist_choice": True,
            },
        )

        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # Fork (see FORK.md): the conversion is one unit. The work item, its
        # property values, cycle and modules, the rebound images and the removal
        # of the draft commit together, so a failure at any step leaves the
        # draft and no work item. Background tasks are queued only once it has
        # committed, so they never see a work item that was rolled back.
        requested_data = json.dumps(
            {**request.data, "assignee_ids": serializer.assigned_trainer_ids}
            if serializer.assigned_trainer_ids
            else request.data,
            cls=DjangoJSONEncoder,
        )
        cycle_id = request.data.get("cycle_id", None)
        module_ids = request.data.get("module_ids", [])
        origin = base_host(request=request, is_app=True)
        actor_id = str(request.user.id)
        try:
            with transaction.atomic():
                self._move_draft_to_issue(
                    request, draft_issue, serializer, requested_data, cycle_id, module_ids, origin, actor_id
                )
        except DraftAlreadyMoved:
            # Fork (FORK.md row 222): a concurrent request moved or deleted
            # the draft first. Same answer as a request that arrives after it,
            # and this one created nothing (the block rolled back).
            return Response(
                {"error": "Draft issue not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except DraftChanged:
            # The draft still exists, but the permission and cycle/module
            # checks above were made against an older version of it. 404 would
            # be false; the client reloads the draft and submits again.
            return Response(
                {"error": "The draft changed while it was being moved. Reload it and try again."},
                status=status.HTTP_409_CONFLICT,
            )

        data = serializer.data
        if serializer.applied_checklist is not None:
            data["checklist"] = checklist_report(serializer.applied_checklist)
        return Response(data, status=status.HTTP_201_CREATED)

    def _move_draft_to_issue(
        self, request, draft_issue, serializer, requested_data, cycle_id, module_ids, origin, actor_id
    ):
        """The success branch of ``create_draft_to_issue``; runs in its transaction.

        Two requests for the same draft (a double submit) must not both create
        a work item. The draft row is locked and re-read first and must still
        be live; a second request waits on the lock and then finds it deleted.
        The checks made before the lock (project, permission, cycle and
        modules) hold only for the version they read, so a draft whose project
        or ``updated_at`` changed since is refused (409), and everything below
        uses the locked row. The final soft delete also only takes a live draft
        and must take it, so a draft deleted by any other path in between rolls
        the whole move back.

        ``FOR NO KEY UPDATE``, not ``FOR UPDATE``: the move never changes the
        draft's key, and the stronger lock would also block the ``KEY SHARE``
        lock that writing a row referencing the draft takes (a bulk asset bind
        setting ``draft_issue_id``), which can deadlock against the rebinding
        below.
        """
        read = draft_issue
        draft_issue = (
            DraftIssue.all_objects.select_for_update(no_key=True)
            .filter(pk=read.pk, created_by_id=read.created_by_id, deleted_at__isnull=True)
            .first()
        )
        if draft_issue is None:
            raise DraftAlreadyMoved()
        if draft_issue.project_id != read.project_id or draft_issue.updated_at != read.updated_at:
            raise DraftChanged()
        draft_id = draft_issue.pk

        serializer.save()
        created_issue_id = serializer.data.get("id", None)

        transaction.on_commit(
            lambda: issue_activity.delay(
                type="issue.activity.created",
                requested_data=requested_data,
                actor_id=actor_id,
                issue_id=str(created_issue_id),
                project_id=str(draft_issue.project_id),
                current_instance=None,
                epoch=int(timezone.now().timestamp()),
                notification=True,
                origin=origin,
            )
        )

        if cycle_id:
            created_records = CycleIssue.objects.create(
                cycle_id=cycle_id,
                issue_id=created_issue_id,
                project_id=draft_issue.project_id,
                workspace_id=draft_issue.workspace_id,
                created_by_id=draft_issue.created_by_id,
                updated_by_id=draft_issue.updated_by_id,
            )
            cycle_instance = json.dumps(
                {
                    "updated_cycle_issues": None,
                    "created_cycle_issues": serializers.serialize("json", [created_records]),
                }
            )
            # Capture Issue Activity
            transaction.on_commit(
                lambda: issue_activity.delay(
                    type="cycle.activity.created",
                    requested_data=None,
                    actor_id=actor_id,
                    issue_id=None,
                    project_id=str(draft_issue.project_id),
                    current_instance=cycle_instance,
                    epoch=int(timezone.now().timestamp()),
                    notification=True,
                    origin=origin,
                )
            )

        if module_ids:
            # bulk create the module
            ModuleIssue.objects.bulk_create(
                [
                    ModuleIssue(
                        module_id=module,
                        issue_id=created_issue_id,
                        workspace_id=draft_issue.workspace_id,
                        project_id=draft_issue.project_id,
                        created_by_id=draft_issue.created_by_id,
                        updated_by_id=draft_issue.updated_by_id,
                    )
                    for module in module_ids
                ],
                batch_size=10,
            )

            # Update the activity
            def queue_module_activities():
                for module in module_ids:
                    issue_activity.delay(
                        type="module.activity.created",
                        requested_data=json.dumps({"module_id": str(module)}),
                        actor_id=actor_id,
                        issue_id=created_issue_id,
                        project_id=draft_issue.project_id,
                        current_instance=None,
                        epoch=int(timezone.now().timestamp()),
                        notification=True,
                        origin=origin,
                    )

            transaction.on_commit(queue_module_activities)

        # Update file assets
        file_assets = FileAsset.objects.filter(draft_issue_id=draft_id)
        file_assets.update(
            issue_id=created_issue_id,
            entity_type=FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
            draft_issue_id=None,
        )
        # Images pasted into the draft that were never bound to it (the
        # create dialog's bind failed or never ran) still belong with the
        # work item that now shows them: the ones its description embeds,
        # that the draft's creator uploaded, in the draft's project.
        for html in {draft_issue.description_html, serializer.data.get("description_html")}:
            bind_embedded_pending_assets(
                html=html,
                workspace_id=draft_issue.workspace_id,
                project_id=draft_issue.project_id,
                uploader_id=draft_issue.created_by_id,
                fields={"issue_id": created_issue_id},
                entity_type=FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
            )

        # Soft-delete the draft without DraftIssue.delete(): that queues the
        # cascade over the draft's children at once, from inside this
        # transaction. A worker could run it before the commit and save
        # stale asset rows over the rebinding above, or soft-delete the
        # children of a draft a failed commit kept. Mark the draft as
        # delete() does, and queue the same cascade once the move commits.
        now = timezone.now()
        deleted = DraftIssue.all_objects.filter(pk=draft_issue.pk, deleted_at__isnull=True).update(
            deleted_at=now, updated_at=now, updated_by_id=request.user.id
        )
        if deleted != 1:
            # Raised inside the transaction: everything above rolls back.
            raise DraftAlreadyMoved()
        transaction.on_commit(
            lambda: soft_delete_related_objects.delay(
                DraftIssue._meta.app_label, DraftIssue._meta.model_name, draft_issue.pk, using=None
            )
        )
