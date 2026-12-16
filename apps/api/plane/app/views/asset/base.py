# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser

# Module imports
from ..base import BaseAPIView, BaseViewSet
from plane.app.permissions import ROLE, WorkspaceMemberPermission
from plane.db.models import (
    DraftIssue,
    FileAsset,
    Issue,
    IssueComment,
    Page,
    Project,
    ProjectMember,
    ProjectPage,
    Workspace,
    WorkspaceMember,
)
from plane.app.serializers import FileAssetSerializer
from plane.settings.storage import S3Storage
from plane.throttles.asset import AssetUploadThrottleMixin
from plane.utils.parsers import DepthLimitedJSONParser
from plane.utils.file_asset_upload import (
    UploadError,
    save_validated_multipart_asset,
    upload_error_payload,
    validate_multipart_upload,
)
from plane.utils.file_asset_permissions import (
    can_manage_project_cover,
    can_mutate_file_asset,
    can_read_file_asset,
    is_retired_asset,
    editable_comment_fields,
    visible_work_item_fields,
)


def _is_active_project_member(*, request, workspace, project_id):
    return ProjectMember.objects.filter(
        project_id=project_id,
        workspace=workspace,
        member=request.user,
        is_active=True,
    ).exists()


def _workspace_entity_fields(*, request, workspace, entity_type, entity_id):
    """Resolve legacy multipart entity identifiers inside the URL workspace."""

    if entity_type == FileAsset.EntityTypeContext.WORKSPACE_LOGO:
        is_admin = WorkspaceMember.objects.filter(
            workspace=workspace,
            member=request.user,
            role=ROLE.ADMIN.value,
            is_active=True,
        ).exists()
        if is_admin and str(entity_id) == str(workspace.id):
            return {}
        return None
    if entity_type == FileAsset.EntityTypeContext.PROJECT_COVER:
        project = Project.objects.filter(id=entity_id, workspace=workspace).first()
        if project and can_manage_project_cover(
            user_id=request.user.id,
            workspace_id=workspace.id,
            project_id=project.id,
        ):
            return {"project_id": project.id}
        return None
    if entity_type in {
        FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
        FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
    }:
        # The rule the v2 endpoints apply, under the work item's own project: an
        # active member of it, to whom the work item is not hidden.
        issue = Issue.objects.filter(id=entity_id, workspace=workspace).first()
        if issue is None or not _is_active_project_member(
            request=request, workspace=workspace, project_id=issue.project_id
        ):
            return None
        fields = visible_work_item_fields(
            user_id=request.user.id,
            workspace=workspace,
            project_id=issue.project_id,
            issue_id=issue.id,
        )
        return None if fields is None else {"project_id": issue.project_id, **fields}
    if entity_type == FileAsset.EntityTypeContext.COMMENT_DESCRIPTION:
        # Only a saved comment the caller may edit, on a work item they can see,
        # as for an upload naming a comment through the v2 endpoints.
        comment = IssueComment.objects.filter(id=entity_id, workspace=workspace).first()
        if comment is None:
            return None
        fields = editable_comment_fields(user_id=request.user.id, workspace=workspace, comment=comment)
        return None if fields is None else {"project_id": comment.project_id, **fields}
    if entity_type == FileAsset.EntityTypeContext.PAGE_DESCRIPTION:
        page = Page.objects.filter(id=entity_id, workspace=workspace).first()
        if page is None:
            return None
        if page.owned_by_id == request.user.id:
            return {"page_id": page.id}
        linked_project_ids = ProjectPage.objects.filter(
            page=page,
            workspace=workspace,
            deleted_at__isnull=True,
        ).values("project_id")
        accessible_project = (
            ProjectMember.objects.filter(
                project_id__in=linked_project_ids,
                workspace=workspace,
                member=request.user,
                is_active=True,
            )
            .values_list("project_id", flat=True)
            .first()
        )
        if page.access == Page.PUBLIC_ACCESS and accessible_project:
            return {"page_id": page.id, "project_id": accessible_project}
        return None
    if entity_type in {
        FileAsset.EntityTypeContext.DRAFT_ISSUE_ATTACHMENT,
        FileAsset.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION,
    }:
        draft_issue = DraftIssue.objects.filter(
            id=entity_id,
            workspace=workspace,
            created_by=request.user,
        ).first()
        if (
            draft_issue
            and ProjectMember.objects.filter(
                project_id=draft_issue.project_id,
                workspace=workspace,
                member=request.user,
                is_active=True,
            ).exists()
        ):
            return {
                "project_id": draft_issue.project_id,
                "draft_issue_id": draft_issue.id,
            }
        return None
    return None


def _unexpected_legacy_fields(request, allowed_fields):
    return set(request.data) - set(allowed_fields)


class FileAssetEndpoint(AssetUploadThrottleMixin, BaseAPIView):
    # Fork (see FORK.md row 248): the depth-limited JSON parser.
    parser_classes = (MultiPartParser, FormParser, DepthLimitedJSONParser)
    permission_classes = [IsAuthenticated, WorkspaceMemberPermission]

    """
    A viewset for viewing and editing task instances.
    """

    def get(self, request, workspace_id, asset_key):
        asset_key = str(workspace_id) + "/" + asset_key
        file_asset = FileAsset.objects.filter(
            asset=asset_key,
            workspace_id=workspace_id,
        ).first()
        if file_asset and can_read_file_asset(user_id=request.user.id, asset=file_asset):
            # Preserve the legacy response contract, which wraps the matching
            # asset in a list even though the identifier resolves one row.
            serializer = FileAssetSerializer([file_asset], context={"request": request}, many=True)
            return Response({"data": serializer.data, "status": True}, status=status.HTTP_200_OK)
        else:
            return Response(
                {"error": "Asset key does not exist", "status": False},
                status=status.HTTP_200_OK,
            )

    def post(self, request, slug):
        # WorkspaceMemberPermission already rejects unknown slugs before this runs.
        # Use .get() so any TOCTOU race still surfaces as a 404 via ObjectDoesNotExist.
        workspace = Workspace.objects.get(slug=slug)
        uploaded_file = request.FILES.get("asset")
        entity_type = request.data.get("entity_type")
        entity_identifier = request.data.get("entity_identifier")
        if _unexpected_legacy_fields(
            request,
            {"asset", "entity_type", "entity_identifier"},
        ):
            return Response(
                {
                    "error": "Legacy upload metadata is not accepted.",
                    "code": "unsupported_legacy_field",
                    "status": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if uploaded_file is None:
            return Response(
                {"error": "A file is required.", "code": "missing_file", "status": False},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if entity_type not in FileAsset.EntityTypeContext.values or not entity_identifier:
            return Response(
                {
                    "error": "A valid entity context is required.",
                    "code": "invalid_entity_context",
                    "status": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        entity_fields = _workspace_entity_fields(
            request=request,
            workspace=workspace,
            entity_type=entity_type,
            entity_id=entity_identifier,
        )
        if entity_fields is None:
            return Response(
                {
                    "error": "The entity context could not be found.",
                    "code": "invalid_entity_context",
                    "status": False,
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            metadata = validate_multipart_upload(
                uploaded_file=uploaded_file,
                entity_type=entity_type,
            )
        except UploadError as error:
            return Response(upload_error_payload(error), status=error.http_status)

        try:
            asset = save_validated_multipart_asset(
                uploaded_file=uploaded_file,
                metadata=metadata,
                storage=S3Storage(request=request, is_server=True),
                namespace=workspace.id,
                created_by_id=request.user.id,
                entity_type=entity_type,
                entity_identifier=entity_identifier,
                workspace_id=workspace.id,
                **entity_fields,
            )
        except UploadError as error:
            return Response(upload_error_payload(error), status=error.http_status)
        return Response(FileAssetSerializer(asset).data, status=status.HTTP_201_CREATED)

    def delete(self, request, workspace_id, asset_key):
        asset_key = str(workspace_id) + "/" + asset_key
        file_asset = FileAsset.objects.filter(
            asset=asset_key,
            workspace_id=workspace_id,
        ).first()
        if file_asset is None or not can_mutate_file_asset(
            user_id=request.user.id,
            asset=file_asset,
        ):
            return Response({"error": "Asset not found."}, status=status.HTTP_404_NOT_FOUND)
        file_asset.is_deleted = True
        file_asset.deleted_at = timezone.now()
        file_asset.save(update_fields=["is_deleted", "deleted_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class FileAssetViewSet(BaseViewSet):
    permission_classes = [IsAuthenticated, WorkspaceMemberPermission]

    def restore(self, request, workspace_id, asset_key):
        asset_key = str(workspace_id) + "/" + asset_key
        file_asset = FileAsset.all_objects.filter(
            asset=asset_key,
            workspace_id=workspace_id,
        ).first()
        if file_asset is None or not can_mutate_file_asset(
            user_id=request.user.id,
            asset=file_asset,
        ):
            return Response({"error": "Asset not found."}, status=status.HTTP_404_NOT_FOUND)
        # Fork (FORK.md row 222): a retired asset's object is gone.
        if is_retired_asset(file_asset):
            return Response({"error": "Asset not found."}, status=status.HTTP_404_NOT_FOUND)
        file_asset.is_deleted = False
        file_asset.deleted_at = None
        file_asset.save(update_fields=["is_deleted", "deleted_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserAssetsEndpoint(AssetUploadThrottleMixin, BaseAPIView):
    parser_classes = (MultiPartParser, FormParser)

    def get(self, request, asset_key):
        files = FileAsset.objects.filter(asset=asset_key, created_by=request.user)
        if files.exists():
            serializer = FileAssetSerializer(files, context={"request": request})
            return Response({"data": serializer.data, "status": True}, status=status.HTTP_200_OK)
        else:
            return Response(
                {"error": "Asset key does not exist", "status": False},
                status=status.HTTP_200_OK,
            )

    def post(self, request):
        uploaded_file = request.FILES.get("asset")
        entity_type = request.data.get("entity_type")
        if _unexpected_legacy_fields(request, {"asset", "entity_type"}):
            return Response(
                {
                    "error": "Legacy upload metadata is not accepted.",
                    "code": "unsupported_legacy_field",
                    "status": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if uploaded_file is None:
            return Response(
                {"error": "A file is required.", "code": "missing_file", "status": False},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if entity_type not in {
            FileAsset.EntityTypeContext.USER_AVATAR,
            FileAsset.EntityTypeContext.USER_COVER,
        }:
            return Response(
                {
                    "error": "A valid user asset context is required.",
                    "code": "invalid_entity_context",
                    "status": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            metadata = validate_multipart_upload(
                uploaded_file=uploaded_file,
                entity_type=entity_type,
            )
        except UploadError as error:
            return Response(upload_error_payload(error), status=error.http_status)

        try:
            asset = save_validated_multipart_asset(
                uploaded_file=uploaded_file,
                metadata=metadata,
                storage=S3Storage(request=request, is_server=True),
                namespace=f"user-{request.user.id}",
                created_by_id=request.user.id,
                entity_type=entity_type,
                entity_identifier=request.user.id,
                user_id=request.user.id,
            )
        except UploadError as error:
            return Response(upload_error_payload(error), status=error.http_status)
        return Response(FileAssetSerializer(asset).data, status=status.HTTP_201_CREATED)

    def delete(self, request, asset_key):
        file_asset = FileAsset.objects.get(asset=asset_key, created_by=request.user)
        file_asset.is_deleted = True
        file_asset.save(update_fields=["is_deleted"])
        return Response(status=status.HTTP_204_NO_CONTENT)
