# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only

from django.core.cache import cache

from plane.app.permissions import ROLE, issue_hidden_from_user
from plane.db.models import FileAsset, Issue, IssueComment, ProjectMember, ProjectPage, WorkspaceMember


# Set in ``storage_metadata`` on an asset retired for good, such as a
# description copy a retried copy task made for an image the record no longer
# embeds: its stored object is gone, so it must not be restored (FORK.md row 222).
RETIRED_MARKER = "RetiredBy"


def is_retired_asset(asset: FileAsset) -> bool:
    """Whether the asset was retired for good and may not be restored."""
    return bool((asset.storage_metadata or {}).get(RETIRED_MARKER))


def is_workspace_asset_admin(*, user_id, workspace_id) -> bool:
    return WorkspaceMember.objects.filter(
        workspace_id=workspace_id,
        member_id=user_id,
        role=ROLE.ADMIN.value,
        is_active=True,
    ).exists()


def _active_project_membership(*, user_id, workspace_id, project_id):
    return ProjectMember.objects.filter(
        project_id=project_id,
        workspace_id=workspace_id,
        member_id=user_id,
        is_active=True,
    )


def can_manage_project_cover(*, user_id, workspace_id, project_id) -> bool:
    """Authorize project-cover changes with the rule project settings use.

    The cover is part of the project's settings, which only a project admin or a
    workspace admin may change (ProjectViewSet.partial_update). Associating a
    cover asset writes project.cover_image_asset directly, so it must not be the
    side door through which a project member changes it.
    """

    return (
        is_workspace_asset_admin(
            user_id=user_id,
            workspace_id=workspace_id,
        )
        or _active_project_membership(
            user_id=user_id,
            workspace_id=workspace_id,
            project_id=project_id,
        )
        .filter(role=ROLE.ADMIN.value)
        .exists()
    )


def _asset_issue_id(asset: FileAsset):
    """The work item an asset belongs to: directly (attachments, description
    images) or through the comment it is embedded in (comment images)."""

    if asset.issue_id:
        return asset.issue_id
    if asset.comment_id:
        # all_objects: a soft-deleted comment still belongs to its work item.
        return IssueComment.all_objects.filter(pk=asset.comment_id).values_list("issue_id", flat=True).first()
    return None


def _bound_to_work_item(asset: FileAsset) -> bool:
    """Whether the asset is bound to a work item or a comment."""
    return bool(asset.issue_id or asset.comment_id)


def visible_work_item_fields(*, user_id, workspace, project_id, issue_id):
    """Fields that anchor a new asset to a work item the caller can see, or None.

    The work item must belong to this workspace and project and must not be hidden
    from the caller: a restricted guest only reaches work items they created, the
    rule ``issue_hidden_from_guest`` applies to the work item sub-resources and the
    dedicated attachment endpoint. A hidden work item gets the same None as a
    missing one, so the response says nothing about whether it exists.
    """
    issue = Issue.objects.filter(id=issue_id, workspace=workspace, project_id=project_id).first()
    if issue is None:
        return None
    if issue_hidden_from_user(
        user_id=user_id,
        project_id=project_id,
        issue_id=issue.id,
        workspace_scope={"workspace_id": workspace.id},
    ):
        return None
    return {"issue_id": issue.id}


# Description images of a record a create form saves only after they are
# uploaded: a new work item or intake item (ISSUE_DESCRIPTION) and a new draft
# (DRAFT_ISSUE_DESCRIPTION). Such an image is uploaded without an entity, held
# as its uploader's pending image of the URL project, and bound to the record by
# the bulk association once it exists.
PENDING_CREATE_ENTITY_TYPES = frozenset(
    {
        FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
        FileAsset.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION,
    }
)


def is_unbound_asset(asset: FileAsset) -> bool:
    """Whether the asset is bound to no work item, comment, draft or page yet."""
    return (
        asset.issue_id is None and asset.draft_issue_id is None and asset.comment_id is None and asset.page_id is None
    )


def is_pending_create_asset(asset: FileAsset) -> bool:
    """Whether the asset is a create form's image not yet bound to its record."""
    return asset.entity_type in PENDING_CREATE_ENTITY_TYPES and is_unbound_asset(asset)


def _is_restricted_guest(*, user_id, workspace_id, project_id) -> bool:
    """A GUEST of a project whose ``guest_view_all_features`` is off: the caller
    ``issue_hidden_from_user`` limits to the work items they created."""
    return ProjectMember.objects.filter(
        workspace_id=workspace_id,
        project_id=project_id,
        member_id=user_id,
        role=ROLE.GUEST.value,
        is_active=True,
        project__guest_view_all_features=False,
    ).exists()


PENDING_EMBED_READ_CACHE_SECONDS = 60


def _pending_embed_cache_key(*, asset_id, user_id) -> str:
    return f"pending_asset_embed_read:{asset_id}:{user_id}"


def pending_asset_embedded_for(*, user_id, asset: FileAsset) -> bool:
    """Whether a work item the caller can see shows this pending image.

    The read fallback for a pending image that is not the caller's. Upstream's
    create dialogs left such rows behind whenever their bind failed, so a saved
    description can embed an image no record owns. The rule follows the public
    board's (row 206): the image is readable where it is shown, but only where its
    uploader showed it. The embedding work item must be:

    - in the asset's own workspace and project, and not deleted;
    - created by the image's uploader, and last updated at or after the image was
      created, so an embed planted in another record, or a record older than the
      image, never counts;
    - not hidden from the caller (a restricted guest: one they created, which
      with the rule above means only when the caller is the uploader).

    Drafts never count: a draft is visible only to its creator, so a draft the
    caller can see that the uploader created would make the caller the uploader,
    who reads the image anyway.

    The filters on workspace, project, creator and deletion come before the
    substring scan so the uploader's index narrows it, and the decision is cached
    per asset and caller for a minute.
    """
    cache_key = _pending_embed_cache_key(asset_id=asset.id, user_id=user_id)
    try:
        cached = cache.get(cache_key)
    except Exception:
        cached = None
    if cached is not None:
        return bool(cached)

    issues = Issue.objects.filter(
        workspace_id=asset.workspace_id,
        project_id=asset.project_id,
        created_by_id=asset.created_by_id,
        deleted_at__isnull=True,
        updated_at__gte=asset.created_at,
    )
    if _is_restricted_guest(user_id=user_id, workspace_id=asset.workspace_id, project_id=asset.project_id):
        issues = issues.filter(created_by_id=user_id)
    decision = issues.filter(description_html__contains=str(asset.id)).exists()

    try:
        cache.set(cache_key, decision, PENDING_EMBED_READ_CACHE_SECONDS)
    except Exception:
        pass
    return decision


def can_edit_work_item(*, user_id, workspace_id, issue) -> bool:
    """The rule work item editing applies (IssueViewSet.partial_update through
    allow_permission): an active member of the work item's project who is an
    administrator or member there, created the work item, or is a workspace
    administrator.

    It is deliberately broader than the update endpoint's queryset: it does not
    exclude archived or triage (intake) work items. The create intake item dialog
    binds its images to the triage work item intake creation makes, which the
    update endpoint does not serve, so excluding triage would strand them; an
    archived work item stays editable through its own endpoints as well."""
    membership = _active_project_membership(
        user_id=user_id,
        workspace_id=workspace_id,
        project_id=issue.project_id,
    )
    if not membership.exists():
        return False
    if issue.created_by_id == user_id:
        return True
    if membership.filter(role__in=[ROLE.ADMIN.value, ROLE.MEMBER.value]).exists():
        return True
    return is_workspace_asset_admin(user_id=user_id, workspace_id=workspace_id)


def can_edit_comment(*, user_id, workspace_id, comment):
    """The rule comment editing applies (IssueCommentViewSet.partial_update through
    allow_permission): an active member of the comment's project who created it, is
    a project administrator, or is a workspace administrator."""
    membership = ProjectMember.objects.filter(
        workspace_id=workspace_id,
        project_id=comment.project_id,
        member_id=user_id,
        is_active=True,
    )
    if not membership.exists():
        return False
    if comment.created_by_id == user_id or membership.filter(role=ROLE.ADMIN.value).exists():
        return True
    return is_workspace_asset_admin(user_id=user_id, workspace_id=workspace_id)


def editable_comment_fields(*, user_id, workspace, comment):
    """Fields for an image added to a saved comment, or None.

    Binding at upload or duplication time follows the rule the bulk association
    applies: the caller may edit the comment, and its work item is not hidden from
    them.
    """
    if not can_edit_comment(user_id=user_id, workspace_id=workspace.id, comment=comment):
        return None
    if issue_hidden_from_user(
        user_id=user_id,
        project_id=comment.project_id,
        issue_id=comment.issue_id,
        workspace_scope={"workspace_id": workspace.id},
    ):
        return None
    return {"comment_id": comment.id}


def can_read_file_asset(*, user_id, asset: FileAsset) -> bool:
    """Authorize private asset reads without treating project_id=NULL as public.

    A restricted guest (a GUEST of a project with ``guest_view_all_features``
    off) only reads the assets of work items they created, together with those
    work items' comments, the rule ``issue_hidden_from_guest`` applies to the
    work item sub-resource endpoints. Every by-id read, check, duplicate and
    copy path goes through this function.
    """

    if asset.user_id:
        return asset.user_id == user_id
    if not WorkspaceMember.objects.filter(
        workspace_id=asset.workspace_id,
        member_id=user_id,
        is_active=True,
    ).exists():
        return False
    if asset.entity_type == FileAsset.EntityTypeContext.WORKSPACE_LOGO:
        return True

    # An older asset stored without a project but bound to a work item or
    # comment belongs to that work item's project and is read under its rules.
    project_id = asset.owning_project_id()
    if project_id is None and _bound_to_work_item(asset):
        return False

    project_membership = None
    if project_id:
        project_membership = _active_project_membership(
            user_id=user_id,
            workspace_id=asset.workspace_id,
            project_id=project_id,
        )
        if not project_membership.exists():
            return False

        issue_id = _asset_issue_id(asset)
        if issue_id and issue_hidden_from_user(
            user_id=user_id,
            project_id=project_id,
            issue_id=issue_id,
            workspace_scope={"workspace_id": asset.workspace_id},
        ):
            return False

        # A create form's image that is not bound yet is its uploader's until
        # the bulk association binds it to a record. Anyone else reads it only
        # where a record they can see in the same project already shows it.
        if is_pending_create_asset(asset):
            return asset.created_by_id == user_id or pending_asset_embedded_for(user_id=user_id, asset=asset)

    if asset.page_id:
        if asset.page.owned_by_id == user_id:
            return True
        if asset.page.access != asset.page.PUBLIC_ACCESS:
            return False
        page_links = ProjectPage.objects.filter(
            page_id=asset.page_id,
            workspace_id=asset.workspace_id,
        )
        if asset.project_id:
            return page_links.filter(project_id=asset.project_id).exists()
        return ProjectMember.objects.filter(
            project_id__in=page_links.values("project_id"),
            workspace_id=asset.workspace_id,
            member_id=user_id,
            is_active=True,
        ).exists()

    if asset.draft_issue_id:
        return asset.created_by_id == user_id and project_membership is not None
    if project_id:
        return True
    return asset.created_by_id == user_id or is_workspace_asset_admin(
        user_id=user_id,
        workspace_id=asset.workspace_id,
    )


def can_mutate_file_asset(*, user_id, asset: FileAsset) -> bool:
    """Authorize delete, restore, completion, and reassociation operations."""

    workspace_admin = is_workspace_asset_admin(
        user_id=user_id,
        workspace_id=asset.workspace_id,
    )
    if asset.entity_type == FileAsset.EntityTypeContext.WORKSPACE_LOGO:
        return workspace_admin
    if asset.entity_type in {
        FileAsset.EntityTypeContext.USER_AVATAR,
        FileAsset.EntityTypeContext.USER_COVER,
    }:
        return asset.user_id == user_id
    if asset.entity_type == FileAsset.EntityTypeContext.PROJECT_COVER:
        return bool(asset.project_id) and can_manage_project_cover(
            user_id=user_id,
            workspace_id=asset.workspace_id,
            project_id=asset.project_id,
        )
    # An older asset stored without a project but bound to a work item or
    # comment belongs to that work item's project and is changed under its rules.
    project_id = asset.owning_project_id()
    if project_id is None and _bound_to_work_item(asset):
        return False
    if project_id:
        project_membership = _active_project_membership(
            user_id=user_id,
            workspace_id=asset.workspace_id,
            project_id=project_id,
        )
        # Active membership of the asset's project first, for a workspace admin
        # too: can_read_file_asset already refuses a non-member, and an asset a
        # caller may not read is not one they may delete, restore or rebind.
        if not project_membership.exists():
            return False
        # A pending image is its uploader's alone to delete, restore or complete,
        # before any administrator rule: nobody else may even read it.
        if is_pending_create_asset(asset):
            return asset.created_by_id == user_id
        # The work item's visibility as well, as for reads and anchoring: a
        # restricted guest changes no asset of a work item hidden from them.
        issue_id = _asset_issue_id(asset)
        if issue_id and issue_hidden_from_user(
            user_id=user_id,
            project_id=project_id,
            issue_id=issue_id,
            workspace_scope={"workspace_id": asset.workspace_id},
        ):
            return False
        return (
            asset.created_by_id == user_id
            or workspace_admin
            or project_membership.filter(role=ROLE.ADMIN.value).exists()
        )
    return asset.created_by_id == user_id or workspace_admin


def bind_embedded_pending_assets(*, html, workspace_id, project_id, uploader_id, fields, entity_type) -> int:
    """Bind the pending images a saved description embeds to its record.

    Used where a record is created from another one without the client binding
    its images, such as converting a draft into a work item. Only images the
    description embeds, uploaded by ``uploader_id``, held in this workspace and
    project and still bound to no record are taken; anything else is left alone.
    """
    from plane.bgtasks.copy_s3_object import extract_asset_ids

    asset_ids = {asset_id for asset_id in extract_asset_ids(html or "", "image-component") if asset_id}
    if not asset_ids:
        return 0
    return FileAsset.objects.filter(
        id__in=asset_ids,
        workspace_id=workspace_id,
        project_id=project_id,
        created_by_id=uploader_id,
        entity_type__in=PENDING_CREATE_ENTITY_TYPES,
        issue_id__isnull=True,
        draft_issue_id__isnull=True,
        comment_id__isnull=True,
        page_id__isnull=True,
    ).update(entity_type=entity_type, **fields)
