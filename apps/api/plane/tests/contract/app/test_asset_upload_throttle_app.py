# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every endpoint that creates a file asset spends one per-user upload budget.

``AssetUploadRateThrottle`` (``asset_upload`` rate, ``ASSET_UPLOAD_RATE_LIMIT``)
first covered only the project asset upload, so a caller could keep adding
stored objects through any other upload route. Every create method now shares
the one cache key and rate: spending the budget on one endpoint refuses the
next upload on every other. Reads, upload completion (PATCH) and deletion are
never counted or refused by it, and one user's budget never limits another's.
"""

import ast
import functools
import inspect
import sys
import textwrap
import time
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.test import RequestFactory
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.exceptions import NotAuthenticated
from django.contrib.auth.models import AnonymousUser
from rest_framework import serializers, status
from rest_framework.test import APIClient

from plane.api.views.asset import GenericAssetEndpoint, UserAssetEndpoint, UserServerAssetEndpoint
from plane.api.views.issue import IssueAttachmentDetailAPIEndpoint, IssueAttachmentListCreateAPIEndpoint
from plane.app.views.asset.base import FileAssetEndpoint, UserAssetsEndpoint
from plane.app.views.asset.v2 import (
    AssetCheckEndpoint,
    AssetRestoreEndpoint,
    DuplicateAssetEndpoint,
    ProjectAssetDownloadEndpoint,
    ProjectAssetEndpoint,
    ProjectBulkAssetEndpoint,
    StaticFileAssetEndpoint,
    UserAssetsV2Endpoint,
    WorkspaceAssetDownloadEndpoint,
    WorkspaceFileAssetEndpoint,
)
from plane.app.views.exporter.base import ExportIssuesEndpoint
from plane.app.views.issue.attachment import IssueAttachmentEndpoint, IssueAttachmentV2Endpoint
from plane.app.views.page.base import PageDuplicateEndpoint
from plane.db.models import (
    DeployBoard,
    FileAsset,
    Issue,
    Page,
    Project,
    ProjectMember,
    ProjectPage,
    User,
    WorkspaceMember,
)
from plane.db.models.issue import IssueAttachment
from plane.ext.views.instance_branding import InstanceLogoEndpoint
from plane.license.models import InstanceAdmin
from plane.settings.storage import S3Storage
from plane.space.views.asset import AssetRestoreEndpoint as SpaceAssetRestoreEndpoint
from plane.space.views.asset import EntityAssetEndpoint, EntityBulkAssetEndpoint
from plane.tests.contract.app import test_google_auth as _google_auth
from plane.tests.support.admin_session import authenticate_admin
from plane.throttles.asset import (
    AssetRateThrottle,
    AssetUploadRateThrottle,
    AssetUploadThrottleMixin,
    IssueExportRateThrottle,
    PageDuplicateRateThrottle,
)
from plane.utils.file_asset_permissions import bind_embedded_pending_assets
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION

setup_instance = _google_auth.setup_instance

# Every view whose POST stores a file: a FileAsset row, a presigned upload for
# one, or (the work item export) the export file its background job writes.
CREATE_ENDPOINTS = [
    UserAssetsV2Endpoint,
    WorkspaceFileAssetEndpoint,
    ProjectAssetEndpoint,
    DuplicateAssetEndpoint,
    IssueAttachmentV2Endpoint,
    FileAssetEndpoint,
    UserAssetsEndpoint,
    IssueAttachmentEndpoint,
    UserAssetEndpoint,
    UserServerAssetEndpoint,
    GenericAssetEndpoint,
    IssueAttachmentListCreateAPIEndpoint,
    EntityAssetEndpoint,
    InstanceLogoEndpoint,
    PageDuplicateEndpoint,
    ExportIssuesEndpoint,
]

# POST views that create nothing: restoring and binding existing assets.
NON_CREATE_POST_ENDPOINTS = [
    AssetRestoreEndpoint,
    ProjectBulkAssetEndpoint,
    SpaceAssetRestoreEndpoint,
    EntityBulkAssetEndpoint,
]

READ_ONLY_ENDPOINTS = [
    StaticFileAssetEndpoint,
    AssetCheckEndpoint,
    WorkspaceAssetDownloadEndpoint,
    ProjectAssetDownloadEndpoint,
    IssueAttachmentDetailAPIEndpoint,
]


def _upload_throttles(view_class, method):
    view = view_class()
    view.request = mock.Mock(method=method)
    return [t for t in view.get_throttles() if isinstance(t, AssetUploadRateThrottle)]


def _key(user):
    return f"throttle_asset_upload_{user.pk}"


def _exhaust(user):
    """Fill the user's shared upload history as a full minute of uploads would."""
    throttle = AssetUploadRateThrottle()
    now = time.time()
    cache.set(_key(user), [now] * throttle.num_requests, throttle.duration)


def _clear_throttles():
    cache.delete_pattern("throttle_asset_*")
    cache.delete_pattern("throttle_issue_export_*")
    cache.delete_pattern("api_key:*")


@pytest.fixture(autouse=True)
def _fresh_throttles():
    _clear_throttles()
    yield
    _clear_throttles()


def _member(workspace, project, role=15):
    user = User.objects.create(email=f"u-{uuid4().hex[:8]}@plane.so", username=uuid4().hex)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=role, is_active=True)
    return user


def _session(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def setup(db, workspace, create_user, api_key_client, setup_instance):
    project = Project.objects.create(name="Alpha", identifier="ALP", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20, is_active=True)
    issue = Issue(name="Work item", project=project, workspace=workspace)
    issue.save(created_by_id=create_user.id)
    board = DeployBoard.objects.create(
        workspace=workspace,
        project=project,
        entity_name="project",
        entity_identifier=project.id,
        is_comments_enabled=True,
    )
    admin = User.objects.create(email=f"admin-{uuid4().hex[:8]}@ops.example", username=uuid4().hex)
    InstanceAdmin.objects.create(instance=setup_instance, user=admin, role=20)
    admin_client = APIClient()
    authenticate_admin(admin_client, admin)
    return {
        "workspace": workspace,
        "project": project,
        "issue": issue,
        "board": board,
        "user": create_user,
        "session": _session(create_user),
        "api": api_key_client,
        "admin": admin,
        "admin_client": admin_client,
    }


def _create_requests(setup):
    """(name, client, acting user, URL) for one POST to every create route."""
    slug = setup["workspace"].slug
    project_id = setup["project"].id
    issue_id = setup["issue"].id
    user = setup["user"]
    session = setup["session"]
    api = setup["api"]
    return [
        ("app v2 user asset", session, user, "/api/assets/v2/user-assets/"),
        ("app v2 workspace asset", session, user, f"/api/assets/v2/workspaces/{slug}/"),
        ("app v2 project asset", session, user, f"/api/assets/v2/workspaces/{slug}/projects/{project_id}/"),
        # A fresh source id each time keeps the per-asset throttle out of the way.
        ("app v2 duplicate", session, user, f"/api/assets/v2/workspaces/{slug}/duplicate-assets/{uuid4()}/"),
        (
            "app v2 attachment",
            session,
            user,
            f"/api/assets/v2/workspaces/{slug}/projects/{project_id}/issues/{issue_id}/attachments/",
        ),
        ("app legacy workspace asset", session, user, f"/api/workspaces/{slug}/file-assets/"),
        ("app legacy user asset", session, user, "/api/users/file-assets/"),
        (
            "app legacy attachment",
            session,
            user,
            f"/api/workspaces/{slug}/projects/{project_id}/issues/{issue_id}/issue-attachments/",
        ),
        ("v1 user asset", api, user, "/api/v1/assets/user-assets/"),
        ("v1 user server asset", api, user, "/api/v1/assets/user-assets/server/"),
        ("v1 generic asset", api, user, f"/api/v1/workspaces/{slug}/assets/"),
        (
            "v1 issue attachment",
            api,
            user,
            f"/api/v1/workspaces/{slug}/projects/{project_id}/issues/{issue_id}/issue-attachments/",
        ),
        (
            "v1 work item attachment",
            api,
            user,
            f"/api/v1/workspaces/{slug}/projects/{project_id}/work-items/{issue_id}/attachments/",
        ),
        ("space board comment image", session, user, f"/api/public/assets/v2/anchor/{setup['board'].anchor}/"),
        ("instance branding logo", setup["admin_client"], setup["admin"], "/api/instances/branding/logo/"),
        (
            "page duplicate",
            session,
            user,
            f"/api/workspaces/{slug}/projects/{project_id}/pages/{_page(setup, [uuid4()]).id}/duplicate/",
        ),
        ("work item export", session, user, f"/api/workspaces/{slug}/export-issues/"),
    ]


# The legacy app uploads and the branding logo take only multipart bodies.
MULTIPART_ROUTES = {
    "app legacy workspace asset",
    "app legacy user asset",
    "app legacy attachment",
    "instance branding logo",
}


def _post(name, client, url):
    # An empty body: the throttle runs before the handler, and below the budget
    # every route answers with its own validation error.
    return client.post(url, {}, format="multipart" if name in MULTIPART_ROUTES else "json")


@pytest.mark.contract
class TestWhichMethodsAreThrottled:
    @pytest.mark.parametrize("view_class", CREATE_ENDPOINTS, ids=lambda c: c.__name__)
    def test_every_create_method_has_the_upload_throttle(self, view_class):
        assert len(_upload_throttles(view_class, "POST")) == 1

    @pytest.mark.parametrize("view_class", CREATE_ENDPOINTS, ids=lambda c: c.__name__)
    @pytest.mark.parametrize("method", ["GET", "HEAD", "PATCH", "PUT", "DELETE"])
    def test_reads_completion_and_deletion_are_not(self, view_class, method):
        assert _upload_throttles(view_class, method) == []

    @pytest.mark.parametrize("view_class", NON_CREATE_POST_ENDPOINTS + READ_ONLY_ENDPOINTS, ids=lambda c: c.__name__)
    def test_routes_that_create_nothing_are_not(self, view_class):
        for method in ("GET", "POST", "PATCH", "DELETE"):
            assert _upload_throttles(view_class, method) == []

    @pytest.mark.django_db
    def test_a_request_another_throttle_refuses_spends_no_upload_budget(self, setup):
        source = uuid4()
        url = f"/api/assets/v2/workspaces/{setup['workspace'].slug}/duplicate-assets/{source}/"
        with (
            mock.patch.object(AssetRateThrottle, "rate", "1/minute", create=True),
            mock.patch.object(AssetUploadRateThrottle, "rate", "60/minute", create=True),
        ):
            setup["session"].post(url, {}, format="json")
            assert setup["session"].post(url, {}, format="json").status_code == 429
        assert len(cache.get(_key(setup["user"]))) == 1

    @pytest.mark.django_db
    def test_exports_have_their_own_per_user_rate(self, setup):
        url = f"/api/workspaces/{setup['workspace'].slug}/export-issues/"
        session = setup["session"]
        with mock.patch.object(IssueExportRateThrottle, "rate", "1/hour", create=True):
            # No provider: the handler refuses it, after both limits were checked.
            assert session.post(url, {}, format="json").status_code == status.HTTP_400_BAD_REQUEST
            refused = session.post(url, {}, format="json")
            assert refused.status_code == status.HTTP_429_TOO_MANY_REQUESTS
            # Reading the export history is not limited by it.
            assert session.get(url, {"per_page": 10, "cursor": "10:0:0"}).status_code == status.HTTP_200_OK
            other = _member(setup["workspace"], setup["project"])
            assert _session(other).post(url, {}, format="json").status_code == status.HTTP_400_BAD_REQUEST
        # The request the export rate refused spent no upload budget.
        assert len(cache.get(_key(setup["user"]))) == 1

    def test_export_rate_applies_to_post_only(self):
        for method, expected in (("POST", 1), ("GET", 0)):
            view = ExportIssuesEndpoint()
            view.request = mock.Mock(method=method)
            assert sum(isinstance(t, IssueExportRateThrottle) for t in view.get_throttles()) == expected

    def test_duplicate_keeps_its_per_asset_throttle(self):
        view = DuplicateAssetEndpoint()
        view.request = mock.Mock(method="POST")
        kinds = [type(t) for t in view.get_throttles()]
        assert AssetRateThrottle in kinds
        assert AssetUploadRateThrottle in kinds


@pytest.mark.contract
class TestTheKey:
    def test_an_authenticated_caller_is_keyed_on_the_user(self):
        throttle = AssetUploadRateThrottle()
        first = mock.Mock(user=mock.Mock(pk="user-1", is_authenticated=True))
        second = mock.Mock(user=mock.Mock(pk="user-2", is_authenticated=True))
        assert throttle.get_cache_key(first, None) == "throttle_asset_upload_user-1"
        assert throttle.get_cache_key(second, None) == "throttle_asset_upload_user-2"

    @pytest.mark.parametrize("forwarded", [None, "198.51.100.7"])
    def test_an_anonymous_caller_is_refused_not_keyed_on_an_address(self, forwarded):
        """X-Forwarded-For is client-written, so no budget is keyed on it."""
        headers = {"HTTP_X_FORWARDED_FOR": forwarded} if forwarded else {}
        request = RequestFactory().post("/", REMOTE_ADDR="192.0.2.1", **headers)
        request.user = AnonymousUser()
        with mock.patch.object(cache, "set") as written, pytest.raises(NotAuthenticated):
            AssetUploadRateThrottle().allow_request(request, mock.Mock(spec=[]))
        written.assert_not_called()


@pytest.mark.contract
@pytest.mark.django_db
class TestTheSharedBudget:
    def test_every_create_route_answers_429_once_the_budget_is_spent(self, setup):
        for name, client, user, url in _create_requests(setup):
            _clear_throttles()
            below = _post(name, client, url)
            assert below.status_code != status.HTTP_429_TOO_MANY_REQUESTS, name
            assert below.status_code < 500, (name, below.status_code)

            _exhaust(user)
            above = _post(name, client, url)
            assert above.status_code == status.HTTP_429_TOO_MANY_REQUESTS, (name, above.status_code)

    def test_uploads_on_one_route_spend_the_budget_of_every_other(self, setup):
        slug = setup["workspace"].slug
        project_id = setup["project"].id
        issue_id = setup["issue"].id
        session = setup["session"]
        payload = {"name": "pasted.png", "type": "image/png", "size": 2048}
        presigned = {"url": "https://s3.test/", "fields": {}}

        with (
            mock.patch.object(AssetUploadRateThrottle, "rate", "3/minute", create=True),
            mock.patch("plane.app.views.asset.v2.S3Storage") as project_storage,
            mock.patch("plane.app.views.issue.attachment.S3Storage") as attachment_storage,
        ):
            project_storage.return_value.generate_presigned_post.return_value = presigned
            attachment_storage.return_value.generate_presigned_post.return_value = presigned

            image = session.post(
                f"/api/assets/v2/workspaces/{slug}/projects/{project_id}/",
                {**payload, "entity_type": FileAsset.EntityTypeContext.ISSUE_DESCRIPTION},
                format="json",
            )
            assert image.status_code == status.HTTP_200_OK, image.data
            attachment = session.post(
                f"/api/assets/v2/workspaces/{slug}/projects/{project_id}/issues/{issue_id}/attachments/",
                payload,
                format="json",
            )
            assert attachment.status_code == status.HTTP_200_OK, attachment.data
            # The public API spends the same budget as the app.
            api = setup["api"].post(f"/api/v1/workspaces/{slug}/assets/", {}, format="json")
            assert api.status_code == status.HTTP_400_BAD_REQUEST

            refused = [
                session.post(f"/api/assets/v2/workspaces/{slug}/duplicate-assets/{uuid4()}/", {}, format="json"),
                session.post(f"/api/workspaces/{slug}/file-assets/", {}, format="multipart"),
                setup["api"].post(
                    f"/api/v1/workspaces/{slug}/projects/{project_id}/work-items/{issue_id}/attachments/",
                    payload,
                    format="json",
                ),
                session.post(f"/api/public/assets/v2/anchor/{setup['board'].anchor}/", {}, format="json"),
            ]
        assert [r.status_code for r in refused] == [status.HTTP_429_TOO_MANY_REQUESTS] * len(refused)
        assert FileAsset.objects.filter(created_by=setup["user"]).count() == 2

    def test_one_users_budget_does_not_limit_another(self, setup):
        other = _member(setup["workspace"], setup["project"])
        _exhaust(setup["user"])
        url = f"/api/assets/v2/workspaces/{setup['workspace'].slug}/projects/{setup['project'].id}/"
        payload = {
            "name": "pasted.png",
            "type": "image/png",
            "size": 2048,
            "entity_type": FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
        }
        with mock.patch("plane.app.views.asset.v2.S3Storage") as storage:
            storage.return_value.generate_presigned_post.return_value = {"url": "https://s3.test/", "fields": {}}
            assert setup["session"].post(url, payload, format="json").status_code == 429
            response = _session(other).post(url, payload, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data
        assert cache.get(_key(other)) is not None

    def test_reads_completion_and_deletion_pass_with_the_budget_spent(self, setup):
        workspace = setup["workspace"]
        project = setup["project"]
        issue = setup["issue"]
        user = setup["user"]
        slug = workspace.slug

        def _asset(**fields):
            return FileAsset.objects.create(
                attributes={"name": "a.png", "type": "image/png", "size": 10},
                asset=f"{workspace.id}/{uuid4().hex}-a.png",
                size=10,
                workspace=workspace,
                created_by=user,
                **fields,
            )

        description = _asset(
            project_id=project.id,
            issue=issue,
            entity_type=FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
        )
        attachment = _asset(
            project_id=project.id,
            issue=issue,
            entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
        )
        readable = _asset(
            project_id=project.id,
            issue=issue,
            entity_type=FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
            is_uploaded=True,
            upload_validation_version=UPLOAD_VALIDATION_VERSION,
        )
        doomed = _asset(
            project_id=project.id,
            issue=issue,
            entity_type=FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
        )
        _exhaust(user)
        history = cache.get(_key(user))

        session = setup["session"]
        with (
            mock.patch("plane.app.views.asset.v2.S3Storage") as storage,
            mock.patch("plane.app.views.issue.attachment.S3Storage") as attachment_storage,
            mock.patch("plane.app.views.asset.v2.complete_asset_upload", return_value=(description, False, None)),
            mock.patch(
                "plane.app.views.issue.attachment.complete_asset_upload", return_value=(attachment, False, None)
            ),
        ):
            storage.return_value.generate_presigned_url.return_value = "https://s3.test/read"
            attachment_storage.return_value.generate_presigned_url.return_value = "https://s3.test/read"
            responses = {
                "project asset read": session.get(
                    f"/api/assets/v2/workspaces/{slug}/projects/{project.id}/{readable.id}/"
                ),
                "asset check": session.get(f"/api/assets/v2/workspaces/{slug}/check/{description.id}/"),
                "attachment list": session.get(
                    f"/api/assets/v2/workspaces/{slug}/projects/{project.id}/issues/{issue.id}/attachments/"
                ),
                "project asset completion": session.patch(
                    f"/api/assets/v2/workspaces/{slug}/projects/{project.id}/{description.id}/", {}, format="json"
                ),
                "attachment completion": session.patch(
                    f"/api/assets/v2/workspaces/{slug}/projects/{project.id}/issues/{issue.id}/attachments/"
                    f"{attachment.id}/",
                    {},
                    format="json",
                ),
                "project asset deletion": session.delete(
                    f"/api/assets/v2/workspaces/{slug}/projects/{project.id}/{doomed.id}/"
                ),
                "v1 attachment list": setup["api"].get(
                    f"/api/v1/workspaces/{slug}/projects/{project.id}/work-items/{issue.id}/attachments/"
                ),
            }
        statuses = {name: response.status_code for name, response in responses.items()}
        assert statuses == {
            "project asset read": status.HTTP_302_FOUND,
            "asset check": status.HTTP_200_OK,
            "attachment list": status.HTTP_200_OK,
            "project asset completion": status.HTTP_204_NO_CONTENT,
            "attachment completion": status.HTTP_204_NO_CONTENT,
            "project asset deletion": status.HTTP_204_NO_CONTENT,
            "v1 attachment list": status.HTTP_200_OK,
        }
        # None of them spent the budget either.
        assert cache.get(_key(user)) == history

    def test_an_anonymous_caller_cannot_reach_an_upload(self, setup):
        anchor = setup["board"].anchor
        response = APIClient().post(f"/api/public/assets/v2/anchor/{anchor}/", {}, format="json")
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
        assert not FileAsset.objects.exists()


def _page(setup, images, owner=None, access=None):
    html = "".join(f'<image-component src="{image}"></image-component>' for image in images)
    page = Page.objects.create(
        name="Source",
        workspace=setup["workspace"],
        owned_by=owner or setup["user"],
        access=Page.PUBLIC_ACCESS if access is None else access,
        description_html=f"<p>text</p>{html}",
    )
    ProjectPage.objects.create(page=page, project=setup["project"], workspace=setup["workspace"])
    return page


def _duplicate_page(client, setup, page, copy=None):
    with (
        mock.patch("plane.app.views.page.base.page_transaction.delay"),
        mock.patch("plane.app.views.page.base.copy_s3_objects_of_description_and_assets.delay") as queued,
    ):
        response = client.post(
            f"/api/workspaces/{setup['workspace'].slug}/projects/{setup['project'].id}/pages/{page.id}/duplicate/",
            {},
            format="json",
        )
    if copy is not None:
        copy.extend(call.kwargs for call in queued.call_args_list)
    return response


@pytest.mark.contract
@pytest.mark.django_db
class TestPageDuplicateSpendsOneUnitPerImage:
    """A page duplicate copies every embedded image in the background."""

    def test_the_cost_is_the_number_of_distinct_images(self, setup):
        first, second = uuid4(), uuid4()
        page = _page(setup, [first, second, first])
        with mock.patch.object(AssetUploadRateThrottle, "rate", "5/minute", create=True):
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            assert len(cache.get(_key(setup["user"]))) == 2
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            # 4 spent, one left: the next copy of two images is refused, as a wait.
            refused = _duplicate_page(setup["session"], setup, page)
            assert refused.status_code == 429
            assert refused.json() == {"error_code": 5900, "error_message": "RATE_LIMIT_EXCEEDED"}
            assert int(refused["Retry-After"]) >= 1
        assert len(cache.get(_key(setup["user"]))) == 4

    def test_a_page_without_images_spends_nothing(self, setup):
        page = _page(setup, [])
        _exhaust(setup["user"])
        assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED

    def test_a_page_larger_than_the_whole_budget_is_refused_up_front(self, setup):
        """Never half-copied: it could not be paid for in any period."""
        page = _page(setup, [uuid4() for _ in range(4)])
        with mock.patch.object(AssetUploadRateThrottle, "rate", "3/minute", create=True):
            response = _duplicate_page(setup["session"], setup, page)
        assert response.status_code == 429
        assert "Retry-After" not in response
        # Marked explicitly: a 429 without Retry-After is not enough to tell it apart.
        assert response.json() == {"error_code": 5901, "error_message": "UPLOAD_EXCEEDS_BUDGET"}
        assert cache.get(_key(setup["user"])) is None
        assert Page.objects.filter(name__endswith="(Copy)").count() == 0

    def test_a_page_exactly_the_size_of_the_budget_is_copied(self, setup):
        page = _page(setup, [uuid4() for _ in range(3)])
        queued = []
        with mock.patch.object(AssetUploadRateThrottle, "rate", "3/minute", create=True):
            assert _duplicate_page(setup["session"], setup, page, queued).status_code == status.HTTP_201_CREATED
        assert len(cache.get(_key(setup["user"]))) == 3
        assert queued[0]["max_copies"] == 3

    def test_the_copy_is_bounded_by_the_charged_count(self, setup):
        page = _page(setup, [uuid4(), uuid4()])
        queued = []
        assert _duplicate_page(setup["session"], setup, page, queued).status_code == status.HTTP_201_CREATED
        assert queued[0]["max_copies"] == 2

        empty = _page(setup, [])
        queued.clear()
        assert _duplicate_page(setup["session"], setup, empty, queued).status_code == status.HTTP_201_CREATED
        assert queued[0]["max_copies"] == 0

    def test_one_image_spelled_three_ways_costs_one_unit(self, setup):
        """The cost counts the ids the copy and the rewrite use (FORK.md row 222)."""
        image = uuid4()
        page = _page(setup, [str(image), str(image).upper(), image.hex])
        queued = []
        assert _duplicate_page(setup["session"], setup, page, queued).status_code == status.HTTP_201_CREATED
        assert len(cache.get(_key(setup["user"]))) == 1
        assert queued[0]["max_copies"] == 1

    def test_the_bound_is_explicit_when_the_upload_rate_is_unset(self, setup):
        """Nothing is charged without a rate; the copy is still bounded."""
        page = _page(setup, [uuid4(), uuid4()])
        queued = []
        with mock.patch.object(AssetUploadRateThrottle, "get_rate", return_value=None):
            assert _duplicate_page(setup["session"], setup, page, queued).status_code == status.HTTP_201_CREATED
        assert queued[0]["max_copies"] == 2

    def test_page_duplicates_have_their_own_per_user_rate(self, setup):
        page = _page(setup, [])
        with mock.patch.object(PageDuplicateRateThrottle, "rate", "2/minute", create=True):
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            refused = _duplicate_page(setup["session"], setup, page)
            assert refused.status_code == 429
            assert refused.json()["error_message"] == "RATE_LIMIT_EXCEEDED"
            other = _member(setup["workspace"], setup["project"], role=20)
            assert _duplicate_page(_session(other), setup, page).status_code == status.HTTP_201_CREATED

    def test_a_request_the_page_rate_refuses_spends_no_upload_budget(self, setup):
        page = _page(setup, [uuid4(), uuid4()])
        with (
            mock.patch.object(PageDuplicateRateThrottle, "rate", "1/minute", create=True),
            mock.patch.object(PageDuplicateEndpoint, "get_upload_cost", autospec=True, return_value=2) as cost,
        ):
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            assert _duplicate_page(setup["session"], setup, page).status_code == 429
        assert len(cache.get(_key(setup["user"]))) == 2
        assert cost.call_count == 1

    def test_another_users_private_page_is_refused_before_any_budget_is_spent(self, setup):
        other = _member(setup["workspace"], setup["project"], role=20)
        page = _page(setup, [uuid4() for _ in range(4)], owner=other, access=Page.PRIVATE_ACCESS)
        response = _duplicate_page(setup["session"], setup, page)
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert cache.get(_key(setup["user"])) is None

    def test_the_cost_of_a_page_the_caller_may_not_copy_is_one_unit(self, setup):
        """Should the permission class ever let it through, the cost reveals nothing."""
        other = _member(setup["workspace"], setup["project"], role=20)
        page = _page(setup, [uuid4() for _ in range(4)], owner=other, access=Page.PRIVATE_ACCESS)
        view = PageDuplicateEndpoint()
        view.kwargs = {"slug": setup["workspace"].slug, "project_id": setup["project"].id, "page_id": page.id}
        assert view.get_upload_cost(mock.Mock(user=setup["user"])) == 1
        view.kwargs["page_id"] = uuid4()
        assert view.get_upload_cost(mock.Mock(user=setup["user"])) == 1


# Routed views whose POST stores files but does not spend the upload budget,
# each with the per-user limit that bounds it instead.
SERVER_SIDE_COPY_ALLOWLIST = {
    # Own per-user throttle (ISSUE_COPY_RATE_LIMIT, 30/hour) on the requests
    # that store files, those with copy_sub_items_from; one stores at most 50
    # (test_issue_copy_sub_items_app.py, TestRateLimit).
    "plane.app.views.issue.base.IssueViewSet",
    # Inherits that throttle, and stores nothing: its own create() never lets
    # the serializer accept copy_sub_items_from and queues no image copy
    # (test_issue_copy_sub_items_app.py, test_the_epic_route_ignores_the_key).
    "plane.ext.views.epic.EpicViewSet",
    # Own per-user (PROJECT_DUPLICATE_USER_RATE, 10/hour) and per-workspace
    # throttles; copies the cover and the work item description images of a
    # project the caller administers.
    "plane.ext.views.project_copy.ProjectDuplicateEndpoint",
    # Re-queues the one failed job of a duplicate already limited above;
    # project administrators only, and only while the job is FAILED. The job
    # skips images it already copied (test_work_item_copy.py, retry test).
    "plane.ext.views.project_copy.ProjectCopyRetryEndpoint",
    # Sign-in and sign-up: the shared authentication adapter mirrors the
    # identity provider's avatar (a URL the provider supplies, not the caller)
    # at sign-up, or at sign-in when profile sync is on, replacing the previous
    # one. Email and magic-code flows carry no avatar. Limited per client by
    # AUTHENTICATION_RATE_LIMIT; the caller has no account to key a budget on.
    "plane.authentication.views.app.email.SignInAuthEndpoint",
    "plane.authentication.views.app.email.SignUpAuthEndpoint",
    "plane.authentication.views.app.magic.MagicGenerateEndpoint",
    "plane.authentication.views.app.magic.MagicSignInEndpoint",
    "plane.authentication.views.app.magic.MagicSignUpEndpoint",
    "plane.authentication.views.space.email.SignInAuthSpaceEndpoint",
    "plane.authentication.views.space.email.SignUpAuthSpaceEndpoint",
    "plane.authentication.views.space.magic.MagicGenerateSpaceEndpoint",
    "plane.authentication.views.space.magic.MagicSignInSpaceEndpoint",
    "plane.authentication.views.space.magic.MagicSignUpSpaceEndpoint",
    "plane.ext.auth.views.saml.SAMLCallbackEndpoint",
    # The Todoist import Execute step stores the CSV source through
    # upload_import_source (the Preview step parses it and stores nothing). It
    # goes to the private imports bucket, never a FileAsset, after the CSV
    # extension, content type and 5 MiB checks. Workspace administrators only,
    # limited per user and per workspace (TODOIST_IMPORT_EXECUTE_*_RATE, 3/hour
    # and 10/hour), TODOIST_IMPORT_MAX_ACTIVE_PER_USER active imports per user
    # (default 1) and TODOIST_IMPORT_MAX_ACTIVE_SOURCE_BYTES_PER_WORKSPACE over
    # the sources of active imports only.
    "plane.ext.views.import_job.TodoistImportEndpoint",
}

# What stores a file. A row of any model with a FileField (FileAsset,
# IssueAttachment, every other one the app registry lists) is a stored file,
# whatever its FileField is given: creating one, saving one unless
# `update_fields` names no FileField, `update()` naming a FileField or
# spreading a mapping the scan cannot read (SPREAD_UPDATE_ALLOWLIST names the
# exceptions), `bulk_update()` unless its literal field list names no
# FileField, and a ModelSerializer of one saving all count. Callees are resolved to the objects
# themselves rather than matched by name, so an alias (`Asset = FileAsset`), a
# manager reached another way (`FileAsset._base_manager`, `self.model.objects`
# where `model` is FileAsset) or a related manager
# (`workspace.assets.create(...)`) is recognised.
FILE_MODEL_MANAGER_CALLS = {"create", "bulk_create", "get_or_create", "update_or_create"}
# S3Storage's storing methods. The name counts whatever the call resolves to, so
# a subclass that overrides one is still recognised.
STORAGE_CALLS = {"generate_presigned_post", "upload_file", "copy_object"}
# Manager and queryset methods that return a queryset of the same model, so a
# chain through them still reaches FileAsset's manager calls.
QUERYSET_CHAIN = {
    "all",
    "annotate",
    "defer",
    "distinct",
    "exclude",
    "filter",
    "none",
    "only",
    "order_by",
    "prefetch_related",
    "select_for_update",
    "select_related",
    "using",
}
# Manager methods that return one instance of the manager's model.
INSTANCE_CALLS = {"get", "first", "last", "earliest", "latest", "create"}
SCAN_DEPTH = 16

# Every object-writing primitive, by method name: boto3's client, transfer and
# resource calls (put, copy and the multipart calls), presigned writes, Django
# storage and FieldFile `save` and `open` for writing. `_object_write` holds the
# rule that tells a write from an unrelated method of the same name. The scan
# counts each wherever it reaches one; below S3Storage, only the modules in
# RAW_OBJECT_WRITE_MODULES may make one.
OBJECT_WRITE_NAMES = {
    # boto3 client calls, keyword-only.
    "put_object",
    "copy_object",
    "create_multipart_upload",
    "upload_part",
    "upload_part_copy",
    "complete_multipart_upload",
    # boto3 transfer calls on a client, Bucket or Object.
    "upload_file",
    "upload_fileobj",
    "copy",
    # boto3 resource actions (Object, MultipartUpload, MultipartUploadPart).
    "put",
    "copy_from",
    "initiate_multipart_upload",
    "upload",
    "complete",
    # Presigned writes.
    "generate_presigned_post",
    "generate_presigned_url",
    # Django Storage and FieldFile.
    "save",
    "open",
}
# The only client methods a presigned URL may sign without counting as a write.
PRESIGNED_READ_METHODS = {"get_object", "head_object"}
# What a value assigned to a FileField must be built from to store a file.
FILE_CLASSES = {
    "File",
    "ContentFile",
    "ImageFile",
    "UploadedFile",
    "SimpleUploadedFile",
    "InMemoryUploadedFile",
    "TemporaryUploadedFile",
}

# Raw object writes: a primitive above that is not a call to S3Storage's own
# method of that name (it binds to S3Storage's signature). Only these modules may
# make one.
RAW_OBJECT_WRITE_MODULES = {
    # S3Storage itself, below its storing methods.
    "settings/storage.py",
    # The Todoist import source, in the private imports bucket and never a
    # FileAsset. Reached from the routed TodoistImportEndpoint (Execute) POST;
    # see SERVER_SIDE_COPY_ALLOWLIST.
    "ext/utils/import_storage.py",
    # The server-generated export file, written by a Celery task the routed
    # ExportIssuesEndpoint POST queues.
    "bgtasks/export_task.py",
    # A management command's permission probe; not routed.
    "db/management/commands/update_bucket.py",
}

# A create-like call on an object the scan cannot resolve counts as storing.
# These are the ones that create something else, as "<where>: <callee>".
UNRESOLVED_CREATE_ALLOWLIST = {
    # The OpenAI client's chat completion: a request to the provider, no object.
    "plane.app.views.external.base.get_llm_response: client.chat.completions.create": "LLM request",
    # Called only with ImportWorkspaceBudget and ImportUserBudget, the Todoist
    # import admission rows.
    "plane.ext.imports.services._create_budget_row: model.objects.create": "import budget row",
}

# `update(**mapping)` on a FileField model counts as storing, since the mapping
# may name a FileField. These functions only ever spread other fields, by
# "<module>.<function>".
SPREAD_UPDATE_ALLOWLIST = {
    # Rebinds pending images to the entity that embeds them: callers pass
    # foreign keys only (issue_id, page_id, comment_id, draft_issue_id), next
    # to entity_type. It never touches the stored object.
    "plane.utils.file_asset_permissions.bind_embedded_pending_assets": "rebinds pending assets",
}

# `getattr(...)(...)` in a routed creating view hides its callee from the scan.
DYNAMIC_CALL_ALLOWLIST: dict[str, str] = {}
# A task dispatched by name (`send_task`, `app.tasks[...]`, `signature("...")`)
# hides its body from the scan too, so application code never does it.

# Routed callbacks without a view class: plain functions, never a file upload.
CLASSLESS_ROUTES = {
    "plane.web.views.csp_report": "logs a CSP violation report; stores no file",
    "plane.web.views.health_check": "answers GET only",
    "plane.web.views.robots_txt": "answers GET only",
}


class _Unknown:
    """An object the scan cannot know (a parameter, a call's result)."""

    def __repr__(self):
        return "<unknown>"


UNKNOWN = _Unknown()


class _Choices(tuple):
    """A local name bound to different objects: any of them."""


class _SuperOf:
    """`super()` inside a method of ``owner``: its attributes come from the MRO after it."""

    def __init__(self, owner):
        self.owner = owner


def _storing_functions():
    from plane.bgtasks.export_task import upload_to_s3
    from plane.ext.utils.import_storage import ImportSourceStorage, upload_import_source
    from plane.utils.file_asset_copy import duplicate_file_asset
    from plane.utils.file_asset_upload import save_validated_multipart_asset

    return [
        save_validated_multipart_asset,
        duplicate_file_asset,
        upload_import_source,
        ImportSourceStorage.upload,
        upload_to_s3,
    ]


def _per_method_classes():
    """Classes the scan follows method by method, never as a whole.

    Reaching ImportSourceStorage (to construct it) is not reaching its upload:
    read and delete store nothing, and its `upload` is a storing function, so
    `ImportSourceStorage().upload(...)` still counts where it is called.
    """
    from plane.ext.utils.import_storage import ImportSourceStorage

    return (ImportSourceStorage,)


def _positional(call):
    return [arg for arg in call.args if not isinstance(arg, ast.Starred)]


def _literal(node):
    return node.value if isinstance(node, ast.Constant) else None


def _object_write(call):
    """The primitive an AST call writes an object with, or None.

    A name shared with unrelated methods needs the shape of the write:
    `put` and `complete` as boto3 resource actions (keyword arguments only),
    `copy` with arguments and not `copy.copy`, `save` with a name and content,
    each by position or keyword (Storage and FieldFile; a model's `save` takes
    neither), `open` with a mode
    that writes, `generate_presigned_url` for any client method but a read.
    """
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
        return None
    name = call.func.attr
    if name not in OBJECT_WRITE_NAMES:
        return None
    positional = _positional(call)
    keywords = {keyword.arg: keyword.value for keyword in call.keywords if keyword.arg}
    if name in ("put", "complete") and positional:
        return None
    if name == "copy":
        if not (call.args or call.keywords):
            return None
        if isinstance(call.func.value, ast.Name) and call.func.value.id == "copy":
            return None
    if name == "save":
        has_name = len(positional) > 0 or "name" in keywords
        has_content = len(positional) > 1 or "content" in keywords
        if not (has_name and has_content):
            return None
    if name == "open":
        mode = positional[1] if len(positional) > 1 else keywords.get("mode")
        if mode is None:
            return None
        literal = _literal(mode)
        if isinstance(literal, str) and not set(literal) & set("wax+"):
            return None
    if name == "generate_presigned_url":
        method = positional[0] if positional else keywords.get("ClientMethod")
        if method is None:
            # S3Storage.generate_presigned_url(object_name=...), which signs get_object.
            return None
        if _literal(method) in PRESIGNED_READ_METHODS:
            return None
    return name


def _is_file(node, file_names=frozenset()):
    """An expression that is itself a file: a File class, ``request.FILES`` or an
    item of it, a local name bound to one, or either side of ``or``/``if``."""
    if isinstance(node, ast.Name):
        return node.id in file_names
    if isinstance(node, ast.Attribute):
        return node.attr == "FILES"
    if isinstance(node, ast.Subscript):
        return _is_file(node.value, file_names)
    if isinstance(node, ast.BoolOp):
        return any(_is_file(value, file_names) for value in node.values)
    if isinstance(node, ast.IfExp):
        return _is_file(node.body, file_names) or _is_file(node.orelse, file_names)
    if isinstance(node, ast.NamedExpr):
        return _is_file(node.value, file_names)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "getlist", "pop", "values"):
            return _is_file(node.func.value, file_names)
        chain = _chain(node.func)
        return bool(chain) and chain[-1][0] in FILE_CLASSES
    return False


def _is_file_value(node, file_names=frozenset()):
    """An expression that builds a file: a File class, anything from request.FILES,
    or a local name bound to either (``file_names``)."""
    if _is_file(node, file_names):
        return True
    for child in ast.walk(node):
        if isinstance(child, ast.Attribute) and child.attr == "FILES":
            return True
        if isinstance(child, ast.Call):
            chain = _chain(child.func)
            if chain and chain[-1][0] in FILE_CLASSES:
                return True
    return False


@functools.lru_cache(maxsize=1)
def _file_field_names():
    from django.apps import apps
    from django.db import models

    return frozenset(
        field.name
        for model in apps.get_models()
        for field in model._meta.get_fields()
        if isinstance(field, models.FileField)
    )


def _file_bound_names(tree):
    """The local names a body binds to a file, directly or through another such name."""
    names = set()
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                value = node.value
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                targets, value = [node.target], node.iter
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                targets, value = [node.optional_vars], node.context_expr
            else:
                continue
            if not _is_file(value, names):
                continue
            for target in targets:
                for child in ast.walk(target):
                    if isinstance(child, ast.Name) and child.id not in names:
                        names.add(child.id)
                        changed = True
    return frozenset(names)


def _file_field_write(node, file_names=frozenset()):
    """A file assigned to a FileField of any model, by attribute or keyword: the field name, or None.

    ``file_names`` are the local names the enclosing body binds to a file
    (``_file_bound_names``), so ``f = request.FILES["f"]; row.asset = f`` counts.
    """
    names = _file_field_names()
    if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Attribute) and target.attr in names and _is_file_value(node.value, file_names):
                return target.attr
    if isinstance(node, ast.Call):
        for keyword in node.keywords:
            if keyword.arg in names and _is_file_value(keyword.value, file_names):
                return keyword.arg
    return None


# boto3's own signatures for the names S3Storage's storing methods share.
def _boto3_upload_file(Filename, Bucket, Key, ExtraArgs=None, Callback=None, Config=None):  # noqa: N803
    pass


def _boto3_copy_object(**kwargs):
    pass


def _boto3_generate_presigned_post(Bucket, Key, Fields=None, Conditions=None, ExpiresIn=3600):  # noqa: N803
    pass


BOTO3_SIGNATURES = {
    "upload_file": _boto3_upload_file,
    "copy_object": _boto3_copy_object,
    "generate_presigned_post": _boto3_generate_presigned_post,
}


def _binds(function, call, *leading):
    try:
        inspect.signature(function).bind(*leading, *call.args, **{k.arg: k.value for k in call.keywords})
    except TypeError:
        return False
    return True


def _calls_s3storage_method(call, name):
    """A call to S3Storage's own storing method of that name: it binds to
    S3Storage's signature and not to boto3's method of the same name."""
    if name not in STORAGE_CALLS:
        return False
    if any(isinstance(arg, ast.Starred) for arg in call.args) or any(k.arg is None for k in call.keywords):
        return False
    return _binds(getattr(S3Storage, name), call, None) and not _binds(BOTO3_SIGNATURES[name], call)


def _raw_write(node, file_names=frozenset()):
    """A raw object write in application code: a primitive below S3Storage, or a file put in a FileField."""
    label = _object_write(node)
    if label and not _calls_s3storage_method(node, label):
        return label
    field = _file_field_write(node, file_names)
    return f"FileField {field}" if field else None


def _name_dispatch(node):
    """A task dispatched by name: `send_task(...)`, `<app>.tasks[...]`, `<app>.tasks.get(...)`,
    `signature("<name>")`."""
    if isinstance(node, ast.Call):
        chain = _chain(node.func)
        name = chain[-1][0] if chain else None
        if name == "send_task":
            return ast.unparse(node.func)
        if name == "get" and len(chain) >= 2 and chain[-2][0] == "tasks":
            return ast.unparse(node.func)
        if name == "signature" and node.args and isinstance(_literal(node.args[0]), str):
            return ast.unparse(node.func)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "tasks":
        return ast.unparse(node)
    return None


def _unnamed_writing_methods(klass):
    """Methods of a class followed method by method that write but are not storing functions."""
    named = _storing_functions()
    unnamed = []
    for attribute, member in vars(klass).items():
        function = member.__func__ if isinstance(member, (staticmethod, classmethod)) else member
        if not inspect.isfunction(function):
            continue
        tree = _source_tree(function)
        file_names = _file_bound_names(tree) if tree is not None else frozenset()
        writes = tree is not None and any(
            _object_write(node) or _file_field_write(node, file_names) for node in ast.walk(tree)
        )
        if writes and not any(function is known for known in named):
            unnamed.append(attribute)
    return unnamed


@functools.lru_cache(maxsize=1)
def _related_accessors():
    """Every related-manager name in the project, with the models it creates."""
    from django.apps import apps

    accessors = {}
    for model in apps.get_models():
        for field in model._meta.get_fields():
            if not (field.one_to_many or field.many_to_many) or field.related_model is None:
                continue
            name = field.get_accessor_name() if field.auto_created else field.name
            if name:
                accessors.setdefault(name, set()).add(field.related_model)
    return accessors


@functools.lru_cache(maxsize=1)
def _file_field_models():
    """Every installed model with a FileField."""
    from django.apps import apps
    from django.db import models

    return tuple(
        model
        for model in apps.get_models()
        if any(isinstance(field, models.FileField) for field in model._meta.get_fields())
    )


def _is_file_model(model):
    """A model with a FileField: a row of it is a stored file, however its file was bound."""
    return inspect.isclass(model) and issubclass(model, _file_field_models())


def _may_write_file_field(call):
    """A model `save()` that may write a FileField: any but one whose literal
    `update_fields` names no FileField."""
    for keyword in call.keywords:
        if keyword.arg is None:
            return True
        if keyword.arg == "update_fields":
            return _names_file_field(keyword.value)
    return True


def _names_file_field(fields):
    """A field list (`update_fields`, `bulk_update`'s fields) that may name a
    FileField: anything but a literal list of names without one."""
    if fields is None:
        return False
    if not isinstance(fields, (ast.List, ast.Tuple, ast.Set)):
        return True
    names = [_literal(element) for element in fields.elts]
    if not all(isinstance(name, str) for name in names):
        return True
    return any(name in _file_field_names() for name in names)


def _update_writes_file_field(call):
    """`update()` naming a FileField: "stores"; spreading a mapping the scan
    cannot read: "spread"; otherwise None. A spread literal dict is read."""
    verdict = None
    for keyword in call.keywords:
        if keyword.arg in _file_field_names():
            return "stores"
        if keyword.arg is not None:
            continue
        mapping = keyword.value
        if isinstance(mapping, ast.Dict) and all(isinstance(_literal(key), str) for key in mapping.keys):
            if any(_literal(key) in _file_field_names() for key in mapping.keys):
                return "stores"
            continue
        verdict = "spread"
    return verdict


def _is_file_model_serializer(obj):
    from rest_framework import serializers

    if not (inspect.isclass(obj) and issubclass(obj, serializers.ModelSerializer)):
        return False
    return _is_file_model(getattr(getattr(obj, "Meta", None), "model", None))


def _related_manager_model(descriptor):
    """The model a related-manager descriptor creates rows of, or None."""
    from django.db.models.fields.related_descriptors import ManyToManyDescriptor, ReverseManyToOneDescriptor

    if isinstance(descriptor, ManyToManyDescriptor):
        return descriptor.rel.related_model if descriptor.reverse else descriptor.rel.model
    if isinstance(descriptor, ReverseManyToOneDescriptor):
        return descriptor.rel.related_model
    return None


def _chain(node):
    """`a.b(x).c` as [("a", False), ("b", True), ("c", False)]; None if not a name chain."""
    parts = []
    called = False
    while isinstance(node, (ast.Attribute, ast.Call)):
        if isinstance(node, ast.Call):
            called = True
            node = node.func
            continue
        parts.append((node.attr, called))
        called = False
        node = node.value
    if isinstance(node, ast.Name):
        parts.append((node.id, called))
        return list(reversed(parts))
    return None


def _called(obj):
    """What calling `obj` gives: a class stands for its instance, else unknown."""
    return obj if inspect.isclass(obj) else UNKNOWN


def _step(obj, name, called):
    from django.db import models

    if obj is UNKNOWN:
        return UNKNOWN
    if isinstance(obj, _SuperOf):
        for klass in obj.owner.__mro__[1:]:
            if name in vars(klass):
                value = vars(klass)[name]
                if isinstance(value, (staticmethod, classmethod)):
                    value = value.__func__
                return _called(value) if called else value
        return UNKNOWN
    if hasattr(obj, "delay") and hasattr(obj, "run"):
        # A Celery task: `.delay(...)` and friends run its body.
        return obj
    if isinstance(obj, (models.Manager, models.QuerySet)):
        if name in QUERYSET_CHAIN:
            return obj
        if called and name in INSTANCE_CALLS:
            return obj.model
    try:
        if inspect.isclass(obj) and not issubclass(obj, models.Model):
            value = inspect.getattr_static(obj, name)
        else:
            # A model's managers (`objects`, `_base_manager`) and related
            # descriptors are what plain attribute access returns.
            value = getattr(obj, name)
    except AttributeError:
        return UNKNOWN
    if isinstance(value, (staticmethod, classmethod)):
        value = value.__func__
    return _called(value) if called else value


def _resolve(chain, namespace, owner):
    """Every object a name chain may refer to; UNKNOWN where it cannot be known.

    The result of calling a class stands for the class (an instance has its
    methods); a queryset method on a manager stands for the manager, and
    `get`, `first` and the like for the manager's model. Any other call's
    result is unknown.
    """
    (head, called), rest = chain[0], chain[1:]
    if head == "super" and called and inspect.isclass(owner):
        objects, called = [_SuperOf(owner)], False
    elif head in ("self", "cls") and owner is not None:
        objects = [owner]
    elif head in namespace:
        value = namespace[head]
        objects = list(value) if isinstance(value, _Choices) else [value]
    else:
        return [UNKNOWN]
    if called:
        objects = [UNKNOWN if obj is UNKNOWN else _called(obj) for obj in objects]
    for name, called in rest:
        objects = [_step(obj, name, called) for obj in objects]
    unique = []
    for obj in objects:
        if not any(obj is seen for seen in unique):
            unique.append(obj)
    return unique


def _unresolved_create_may_store(chain):
    """A create-like call on an unresolvable object, unless the related manager
    it goes through is known and creates only models without a FileField."""
    if len(chain) >= 3:
        models_created = _related_accessors().get(chain[-2][0])
        if models_created and not any(_is_file_model(model) for model in models_created):
            return False
    return True


def _call_stores(call, owner, namespace, file_names=frozenset()):
    """How one call node stores a row of a FileField model or an object, or None.

    Returns "stores" when it does, "unresolved" when a create-like call on an
    object the scan cannot resolve might, "spread" for `update(**mapping)` on a
    FileField model (a store outside SPREAD_UPDATE_ALLOWLIST).
    """
    from django.db import models

    chain = _chain(call.func)
    if not chain:
        return None
    name = chain[-1][0]
    if name in STORAGE_CALLS or _object_write(call) or _file_field_write(call, file_names):
        return "stores"
    for callee in _resolve(chain, namespace, owner):
        if callee is UNKNOWN:
            continue
        if _is_file_model(callee) or any(callee is known for known in _storing_functions()):
            return "stores"
        bound_to = getattr(callee, "__self__", None)
        if name in FILE_MODEL_MANAGER_CALLS and _is_file_model(getattr(bound_to, "model", None)):
            return "stores"
    if len(chain) == 1:
        return None
    verdict = None
    for base in _resolve(chain[:-1], namespace, owner):
        if base is UNKNOWN:
            if name in FILE_MODEL_MANAGER_CALLS and _unresolved_create_may_store(chain):
                verdict = verdict or "unresolved"
            if name == "save" and _is_file_model_serializer(getattr(owner, "serializer_class", None)):
                return "stores"
        elif name in FILE_MODEL_MANAGER_CALLS and _is_file_model(_related_manager_model(base)):
            return "stores"
        elif name == "save" and _is_file_model_serializer(base):
            return "stores"
        elif name == "save" and _is_file_model(base) and _may_write_file_field(call):
            # An instance of a FileField model (`row = Model.objects.get(...)`).
            return "stores"
        elif isinstance(base, (models.Manager, models.QuerySet)) and _is_file_model(base.model):
            if name == "update" and _update_writes_file_field(call):
                return _update_writes_file_field(call)
            if name == "bulk_update":
                positional = _positional(call)
                fields = positional[1] if len(positional) > 1 else None
                fields = next((k.value for k in call.keywords if k.arg == "fields"), fields)
                if fields is None or _names_file_field(fields):
                    return "stores"
        elif isinstance(base, _SuperOf) and name in ("create", "save") and _is_file_model_serializer(base.owner):
            return "stores"
    return verdict


def _source_tree(obj):
    try:
        source = inspect.getsource(obj)
    except (OSError, TypeError):
        return None
    try:
        return ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return None


def _scannable(obj):
    """Fork or upstream application code, not a model, Django or DRF."""
    from django.db import models

    if obj is UNKNOWN:
        return None
    target = getattr(obj, "run", obj) if hasattr(obj, "delay") else obj
    module = getattr(target, "__module__", "") or ""
    if not module.startswith("plane."):
        return None
    if inspect.isclass(target) and issubclass(target, models.Model):
        return None
    if any(target is klass for klass in _per_method_classes()):
        return None
    if inspect.isclass(target) or inspect.isfunction(target) or inspect.ismethod(target):
        return target
    return None


def _assigned_names(target):
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for element in target.elts for name in _assigned_names(element)]
    if isinstance(target, ast.Starred):
        return _assigned_names(target.value)
    return []


def _namespace(obj, tree, owner):
    """Module globals, imports made inside the body and local bindings.

    A name bound in the body keeps every object it is bound to, the module
    global of that name included: one object when they are all the same,
    otherwise any of them.
    """
    module = sys.modules.get(obj.__module__)
    namespace = dict(vars(module)) if module else {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported = __import__(node.module, fromlist=["*"])
            for alias in node.names:
                if hasattr(imported, alias.name):
                    namespace[alias.asname or alias.name] = getattr(imported, alias.name)
                else:
                    try:
                        namespace[alias.asname or alias.name] = __import__(
                            f"{node.module}.{alias.name}", fromlist=["*"]
                        )
                    except ImportError:
                        pass
    bindings = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    chain = _chain(node.value)
                    values = _resolve(chain, namespace, owner) if chain else [UNKNOWN]
                else:
                    values = [UNKNOWN]
                for name in _assigned_names(target):
                    bindings.setdefault(name, []).extend(values)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.withitem, ast.NamedExpr)):
            target = node.optional_vars if isinstance(node, ast.withitem) else node.target
            for name in _assigned_names(target) if target is not None else []:
                bindings.setdefault(name, []).append(UNKNOWN)
    for name, values in bindings.items():
        if name in namespace:
            current = namespace[name]
            values = [*values, *(current if isinstance(current, _Choices) else [current])]
        unique = []
        for value in values:
            if not any(value is seen for seen in unique):
                unique.append(value)
        namespace[name] = unique[0] if len(unique) == 1 else _Choices(unique)
    return namespace


def _is_dynamic_call(node):
    """`getattr(...)(...)`: a callee chosen at run time."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Call)
        and isinstance(node.func.func, ast.Name)
        and node.func.func.id == "getattr"
    )


class ScanResult:
    def __init__(self):
        self.stores = []  # (where, callee) of calls that store
        self.unresolved = []  # (where, callee) of create-like calls on unknown objects
        self.dynamic = []  # (where, callee) of getattr(...)(...) in the view's classes
        self.truncated = []  # objects left unscanned at SCAN_DEPTH
        self.allowed_spread = []  # SPREAD_UPDATE_ALLOWLIST functions reached

    def __bool__(self):
        return bool(self.stores or self.unresolved)


def _enclosing_class(function):
    """The class a method scanned on its own was defined in, for `self` and `cls`."""
    module = sys.modules.get(getattr(function, "__module__", ""))
    path = getattr(function, "__qualname__", "").split(".")[:-1]
    obj = module
    for part in path:
        obj = getattr(obj, part, None)
    return obj if inspect.isclass(obj) else None


def _where(obj):
    return f"{obj.__module__}.{obj.__qualname__}"


def _scan(view_class):
    """What the view, or anything it references transitively, stores.

    Scans every application class in the view's MRO, then follows every name
    each scanned body references and every callee it calls, whatever the call's
    result is used for (module globals, imports made inside the body, local
    bindings, ``self`` attributes, Celery tasks through ``run``), breadth first
    up to SCAN_DEPTH levels. Anything deeper is reported in ``truncated``.
    """
    from collections import deque

    result = ScanResult()
    roots = [klass for klass in view_class.__mro__ if _scannable(klass)]
    pending = deque((klass, view_class, 0) for klass in roots)
    queued = {id(klass) for klass in roots}
    while pending:
        obj, owner, depth = pending.popleft()
        tree = _source_tree(obj)
        if tree is None:
            continue
        next_owner = obj if inspect.isclass(obj) else (owner or _enclosing_class(obj))
        namespace = _namespace(obj, tree, next_owner)
        file_names = _file_bound_names(tree)
        # `Other.helper` means the helper, not every method of `Other`.
        inner = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}

        def follow(chain):
            for candidate in _resolve(chain, namespace, next_owner):
                target = _scannable(candidate)
                if target is None or id(target) in queued:
                    continue
                if depth + 1 > SCAN_DEPTH:
                    if _where(target) not in result.truncated:
                        result.truncated.append(_where(target))
                    continue
                queued.add(id(target))
                pending.append((target, next_owner if chain[0][0] in ("self", "cls") else None, depth + 1))

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if depth == 0 and _is_dynamic_call(node):
                    result.dynamic.append((_where(obj), ast.unparse(node.func)))
                verdict = _call_stores(node, next_owner, namespace, file_names)
                if verdict is not None:
                    entry = (_where(obj), ast.unparse(node.func))
                    if verdict == "spread":
                        if entry[0] in SPREAD_UPDATE_ALLOWLIST:
                            result.allowed_spread.append(entry[0])
                        else:
                            verdict = "stores"
                    if verdict == "stores":
                        result.stores.append(entry)
                        return result
                    if verdict == "unresolved" and f"{entry[0]}: {entry[1]}" not in UNRESOLVED_CREATE_ALLOWLIST:
                        result.unresolved.append(entry)
                # Every callee, however its result is used (`helper(x).data`).
                chain = _chain(node.func)
                if chain:
                    follow(chain)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and _file_field_write(node, file_names):
                result.stores.append((_where(obj), ast.unparse(node)))
                return result
            if isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in inner:
                chain = _chain(node)
                if chain:
                    follow(chain)
    return result


def _stores_files(view_class):
    return bool(_scan(view_class))


def _post_handlers(view_class, callback):
    """The handler names POST dispatches to through one route of the view.

    A ViewSet route maps methods to actions (`{"post": "create"}`); a plain
    view handles POST in `post`.
    """
    actions = getattr(callback, "actions", None)
    if actions is not None:
        return {actions["post"]} if "post" in actions else set()
    return {"post"} if hasattr(view_class, "post") else set()


def _routed_post_handlers():
    """Every routed view class with the handlers POST reaches it through, and
    the qualified names of routed callbacks that have no view class."""
    found = {}
    classless = set()

    def walk(patterns):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns)
            elif isinstance(pattern, URLPattern):
                callback = pattern.callback
                view = getattr(callback, "view_class", None) or getattr(callback, "cls", None)
                if view is None:
                    classless.add(f"{callback.__module__}.{callback.__qualname__}")
                else:
                    found.setdefault(view, set()).update(_post_handlers(view, callback))

    walk(get_resolver().url_patterns)
    return found, classless


def _creates(view_class, handlers=()):
    """A view creates when it has `post` or `create` (a ViewSet maps POST to it)."""
    return bool(handlers) or hasattr(view_class, "post") or hasattr(view_class, "create")


def _post_upload_throttles(view_class, handler):
    """Upload throttles on a POST that dispatches to `handler`."""
    view = view_class()
    view.request = mock.Mock(method="POST")
    view.action = handler
    return [t for t in view.get_throttles() if isinstance(t, AssetUploadRateThrottle)]


def _spends_upload_budget(view_class, handlers):
    """The mixin is applied and every POST handler carries exactly one upload throttle."""
    if not issubclass(view_class, AssetUploadThrottleMixin):
        return False
    handlers = handlers or {"post" if hasattr(view_class, "post") else "create"}
    return all(
        hasattr(view_class, handler) and len(_post_upload_throttles(view_class, handler)) == 1 for handler in handlers
    )


def _name(view):
    return f"{view.__module__}.{view.__qualname__}"


# Module-level stand-ins for the scan's self-tests.
AliasedAsset = FileAsset


def _stores_in_storage(storage, key):
    return storage.upload_file(b"", key)


def _make_asset(request):
    return FileAsset.objects.create(asset="x")


def _scan_depth_one():
    return _scan_depth_two()


def _scan_depth_two():
    return FileAsset.objects.create(asset="x")


class _AssetSerializer(serializers.ModelSerializer):
    class Meta:
        model = FileAsset
        fields = ["id"]


class _SuperAssetSerializer(_AssetSerializer):
    def create(self, validated_data):
        return super().create(validated_data)


class _BoundFileProbe:
    """A view body that puts an uploaded file in a FileField through a local name."""

    def post(self, request):
        upload = request.FILES["file"]
        attachment = SimpleNamespace()
        attachment.asset = upload


class _AttachmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueAttachment
        fields = ["id", "asset"]


# Files that reach a FileField where the binding rule cannot follow them: a
# helper's result, a parameter, a tuple and `self`. The row is what counts.
def _uploaded_file(request):
    return request.FILES["file"]


def _put_in_file_field(row, upload):
    row.asset = upload


class _HelperResultProbe:
    def post(self, request):
        return IssueAttachment.objects.create(asset=_uploaded_file(request))


class _ParameterProbe:
    def post(self, request):
        attachment = IssueAttachment.objects.get(pk=request.data["id"])
        _put_in_file_field(attachment, request.FILES["file"])
        attachment.save()


class _TupleProbe:
    def post(self, request):
        upload, name = request.FILES["file"], request.data["name"]
        attachment = IssueAttachment(attributes={"name": name})
        attachment.asset = upload
        attachment.save()


class _SelfProbe:
    def post(self, request):
        self.upload = request.FILES["file"]
        asset = FileAsset.objects.get(pk=request.data["id"])
        asset.asset = self.upload
        asset.save()


class _SerializerProbe:
    def post(self, request):
        serializer = _AttachmentSerializer(data={"asset": _uploaded_file(request)})
        serializer.is_valid(raise_exception=True)
        return serializer.save()


class _UpdateProbe:
    def post(self, request):
        return IssueAttachment.objects.filter(pk=request.data["id"]).update(asset=_uploaded_file(request))


class _SpreadUpdateProbe:
    def post(self, request):
        fields = {"asset": _uploaded_file(request)}
        return IssueAttachment.objects.filter(pk=request.data["id"]).update(**fields)


class _LiteralSpreadUpdateProbe:
    def post(self, request):
        return FileAsset.objects.filter(pk=request.data["id"]).update(**{"asset": _uploaded_file(request)})


class _BulkUpdateProbe:
    def post(self, request):
        rows = list(IssueAttachment.objects.filter(pk=request.data["id"]))
        for row in rows:
            _put_in_file_field(row, request.FILES["file"])
        return IssueAttachment.objects.bulk_update(rows, ["asset"])


class _RebindProbe:
    def post(self, request):
        return bind_embedded_pending_assets(html="", workspace_id=1, project_id=1, uploader_id=1, fields={})


class _PerMethodProbe:
    def read(self, client):
        return client.get_object(Bucket="b", Key="k")

    def store(self, client):
        return client.put_object(Bucket="b", Key="k", Body=b"")


class _OverridingStorage(S3Storage):
    def upload_file(self, *args, **kwargs):
        return super().upload_file(*args, **kwargs)


@pytest.mark.contract
class TestEveryRoutedStoringViewIsThrottled:
    """Only POST is checked: it is the one method that creates an upload.

    Completion (PATCH), reads and deletion never spend the budget, which
    ``TestWhichMethodsAreThrottled`` checks for the known endpoints.
    """

    def test_every_routed_view_whose_post_stores_files_spends_the_upload_budget(self):
        routed, classless = _routed_post_handlers()
        assert classless <= set(CLASSLESS_ROUTES), sorted(classless - set(CLASSLESS_ROUTES))

        storing, truncated, dynamic = {}, {}, {}
        for view, handlers in routed.items():
            if not _creates(view, handlers):
                continue
            result = _scan(view)
            if result:
                storing[view] = handlers
            elif result.truncated:
                # A verdict of "stores nothing" is only as deep as the scan went.
                truncated[_name(view)] = result.truncated
            unlisted = [f"{where}: {callee}" for where, callee in result.dynamic]
            unlisted = [entry for entry in unlisted if entry not in DYNAMIC_CALL_ALLOWLIST]
            if unlisted:
                dynamic[_name(view)] = unlisted
        assert truncated == {}
        assert dynamic == {}
        names = {_name(view) for view in storing}

        # The scan must find what is known, or it is checking nothing.
        assert {_name(view) for view in CREATE_ENDPOINTS} <= names
        # No stale allowlist entry.
        assert SERVER_SIDE_COPY_ALLOWLIST <= names

        unthrottled = sorted(
            _name(view)
            for view, handlers in storing.items()
            if _name(view) not in SERVER_SIDE_COPY_ALLOWLIST and not _spends_upload_budget(view, handlers)
        )
        assert unthrottled == []

    def test_no_allowlist_entry_is_stale(self):
        routed, classless = _routed_post_handlers()
        assert set(CLASSLESS_ROUTES) <= classless
        seen_unresolved, seen_dynamic, seen_spread = set(), set(), set()
        for view, handlers in routed.items():
            if not _creates(view, handlers):
                continue
            with mock.patch(f"{__name__}.UNRESOLVED_CREATE_ALLOWLIST", {}):
                result = _scan(view)
            seen_unresolved |= {f"{where}: {callee}" for where, callee in result.unresolved}
            seen_dynamic |= {f"{where}: {callee}" for where, callee in result.dynamic}
            seen_spread |= set(result.allowed_spread)
        assert set(UNRESOLVED_CREATE_ALLOWLIST) <= seen_unresolved
        assert set(SPREAD_UPDATE_ALLOWLIST) <= seen_spread
        assert set(DYNAMIC_CALL_ALLOWLIST) <= seen_dynamic

    @staticmethod
    def _application_trees():
        import pathlib

        from django.conf import settings as django_settings

        plane = pathlib.Path(django_settings.BASE_DIR)
        for path in sorted(plane.rglob("*.py")):
            if "tests" in path.parts:
                continue
            yield path.relative_to(plane).as_posix(), ast.parse(path.read_text(encoding="utf-8"))

    def test_raw_object_writes_stay_in_their_modules(self):
        writers = {}
        for module, tree in self._application_trees():
            file_names = _file_bound_names(tree)
            for node in ast.walk(tree):
                label = _raw_write(node, file_names)
                if label:
                    writers.setdefault(module, set()).add(label)
        assert set(writers) == RAW_OBJECT_WRITE_MODULES, writers

    def test_no_application_code_dispatches_a_task_by_name(self):
        found = [
            f"{module}:{node.lineno}: {_name_dispatch(node)}"
            for module, tree in self._application_trees()
            for node in ast.walk(tree)
            if _name_dispatch(node)
        ]
        assert found == []

    @pytest.mark.parametrize(
        "source",
        [
            "app.send_task('plane.bgtasks.x')",
            "current_app.tasks['plane.bgtasks.x'].delay()",
            "current_app.tasks.get('plane.bgtasks.x')",
            "signature('plane.bgtasks.x').delay()",
        ],
    )
    def test_a_task_dispatched_by_name_is_recognised(self, source):
        assert any(_name_dispatch(node) for node in ast.walk(ast.parse(source)))

    def test_every_writing_method_of_a_per_method_class_is_named(self):
        for klass in _per_method_classes():
            assert _unnamed_writing_methods(klass) == [], klass
        # A writing method nobody named is caught.
        assert _unnamed_writing_methods(_PerMethodProbe) == ["store"]

    @pytest.mark.parametrize(
        "source",
        [
            "storage.save(name, content)",
            "default_storage.save('a.txt', ContentFile(b'x'))",
            "instance.asset.save(name, content, save=True)",
            "storage.save(name=key, content=data)",
            "storage.save(key, content=data)",
            "instance.asset.save(content=data, name=key)",
            "storage.open(name, 'wb')",
            "storage.open(name, mode='a')",
            "storage.open(name, mode)",
            "s3.Object(bucket, key).put(Body=data)",
            "s3.Object(bucket, key).copy({'Bucket': bucket, 'Key': src})",
            "s3.Object(bucket, key).copy_from(CopySource=src)",
            "client.copy(source, bucket, key)",
            "client.create_multipart_upload(Bucket=bucket, Key=key)",
            "client.upload_part(Bucket=bucket, Key=key, PartNumber=1, UploadId=u, Body=b)",
            "client.upload_part_copy(Bucket=bucket, Key=key, CopySource=src, PartNumber=1, UploadId=u)",
            "client.complete_multipart_upload(Bucket=bucket, Key=key, UploadId=u, MultipartUpload=parts)",
            "obj.initiate_multipart_upload()",
            "upload.complete(MultipartUpload=parts)",
            "part.upload(Body=data)",
            "client.generate_presigned_url('put_object', Params=params)",
            "client.generate_presigned_url(ClientMethod=method, Params=params)",
            "client.upload_file(path, bucket, key)",
            # boto3's own keyword-only copy, not S3Storage's wrapper.
            "client.copy_object(Bucket=bucket, CopySource=src, Key=key)",
        ],
    )
    def test_each_object_write_primitive_is_recognised(self, source):
        calls = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]
        assert any(_raw_write(node) for node in calls)
        assert "stores" in self._verdicts(source)

    @pytest.mark.parametrize(
        "source",
        [
            "attachment.asset = request.FILES['file']",
            "attachment.asset = File(handle)",
            "IssueAttachment(asset=ContentFile(data, name='a.txt'))",
            # Through a local name bound to a file, at any remove.
            "upload = request.FILES['file']\nattachment.asset = upload",
            "upload = File(handle)\nalias = upload\nIssueAttachment(asset=alias)",
            "for upload in request.FILES.getlist('files'):\n    attachment.asset = upload",
            "with ContentFile(data, name='a.txt') as upload:\n    attachment.asset = upload",
            "if (upload := request.FILES.get('file')):\n    attachment.asset = upload",
        ],
    )
    def test_a_file_put_in_a_file_field_is_recognised(self, source):
        tree = ast.parse(source)
        file_names = _file_bound_names(tree)
        assert any(_file_field_write(node, file_names) for node in ast.walk(tree))
        assert any(_raw_write(node, file_names) for node in ast.walk(tree))

    def test_every_model_with_a_file_field_is_pinned(self):
        """The models come from the app registry, not a list kept by hand."""
        assert {FileAsset, IssueAttachment} <= set(_file_field_models())
        assert all(_is_file_model(model) for model in _file_field_models())
        assert not _is_file_model(Issue)

    @pytest.mark.parametrize(
        "probe",
        [
            _HelperResultProbe,
            _ParameterProbe,
            _TupleProbe,
            _SelfProbe,
            _SerializerProbe,
            _UpdateProbe,
            _SpreadUpdateProbe,
            _LiteralSpreadUpdateProbe,
            _BulkUpdateProbe,
        ],
    )
    def test_a_file_model_row_stores_however_its_file_was_bound(self, probe, monkeypatch):
        assert _scan(probe).stores
        # Without the pinned models only the binding rule is left, and it misses each.
        monkeypatch.setattr(sys.modules[__name__], "_file_field_models", lambda: ())
        assert not _scan(probe)

    def test_a_spread_update_counts_unless_its_function_is_allowed(self, monkeypatch):
        """`update(**mapping)` may name a FileField: it stores, except in a
        function SPREAD_UPDATE_ALLOWLIST names, which is recorded instead."""
        assert self._verdicts("FileAsset.objects.filter(pk=1).update(**fields)") == {"spread"}

        result = _scan(_RebindProbe)
        assert not result
        assert result.allowed_spread == ["plane.utils.file_asset_permissions.bind_embedded_pending_assets"]
        monkeypatch.setattr(sys.modules[__name__], "SPREAD_UPDATE_ALLOWLIST", {})
        assert _scan(_RebindProbe).stores

    def test_a_file_bound_to_a_local_name_stores_in_a_scanned_view(self):
        """The scan sees the local binding: a view that assigns it to a FileField stores."""
        assert _scan(_BoundFileProbe).stores

    @pytest.mark.parametrize(
        "source",
        [
            "issue.save()",
            "issue.save(update_fields=['name'])",
            "request.data.copy()",
            "copy.copy(value)",
            "remap.put('state', source_id, row_id)",
            "storage.open(name)",
            "storage.open(name, 'rb')",
            "client.generate_presigned_url('get_object', Params=params)",
            "storage.generate_presigned_url(object_name=key, disposition='inline')",
            "asset.asset = key",
            "upload = request.data['key']\nattachment.asset = upload",
            # A value computed from a file is not the file.
            "metadata = validate(uploaded_file=request.FILES['f'])\nkey = build(metadata.name)\nrow.asset = key",
            "storage.save(name=key)",
            "issue.save(content=data)",
            # S3Storage's own wrappers: counted by the scan, not raw writes.
            "storage.upload_file(file_obj=f, object_name=key, content_type=mime)",
            "storage.copy_object(source_key, destination_key, source_etag=etag)",
            "storage.generate_presigned_post(object_name=key, file_type=mime, file_size=size)",
        ],
    )
    def test_lookalikes_are_not_raw_writes(self, source):
        assert not any(_raw_write(node) for node in ast.walk(ast.parse(source)))

    @pytest.mark.parametrize(
        "source",
        [
            "FileAsset(name='x').save()",
            "AliasedAsset(name='x').save()",
            "FileAsset.objects.create(asset='x')",
            "FileAsset.objects.bulk_create(rows)",
            "FileAsset._base_manager.bulk_create(rows)",
            "AliasedAsset.objects.filter(a=1).get_or_create(asset='x')",
            "FileAsset.objects.update_or_create(asset='x')",
            "storage.upload_file(data, key)",
            "storage.copy_object(a, b)",
            "S3Storage().generate_presigned_post(object_name='x')",
            "S3Storage(request=r).upload_file(data, key)",
            # A subclass that overrides a storing method: the name counts.
            "_OverridingStorage().upload_file(data, key)",
            "Workspace.assets.create(asset='x')",
            "Workspace.objects.get(slug='x').assets.create(asset='x')",
            "save_validated_multipart_asset(request)",
            "_AssetSerializer(data=d).save()",
            # Any model with a FileField, whatever the field is given.
            "IssueAttachment(asset=key).save()",
            "IssueAttachment.objects.create(asset=key)",
            "Issue.objects.get(pk=1).issue_attachment.create(asset=key)",
            "IssueAttachment.objects.get(pk=1).save()",
            "FileAsset.objects.get(pk=1).save()",
            "FileAsset.objects.get(pk=1).save(update_fields=['asset', 'size'])",
            "FileAsset.objects.get(pk=1).save(update_fields=fields)",
            "FileAsset.objects.get(pk=1).save(**options)",
            "IssueAttachment.objects.filter(pk=1).update(asset=key)",
            "IssueAttachment.objects.filter(pk=1).update(**{'asset': key})",
            "IssueAttachment.objects.bulk_update(rows, ['asset'])",
            "FileAsset.objects.bulk_update(rows, fields=fields)",
            "FileAsset.objects.bulk_update(rows, ('size', 'asset'))",
            "_AttachmentSerializer(data=d).save()",
            # Stores outside FileAsset: the import source and the export file.
            "upload_import_source(content, key)",
            "ImportSourceStorage().upload(content, key)",
            "upload_to_s3(zip_file, workspace_id, token, slug)",
            # A raw boto3 write, whatever the client is called.
            "client.upload_fileobj(data, bucket, key)",
            "self.s3_client.put_object(Bucket=bucket, Key=key, Body=data)",
        ],
    )
    def test_the_scan_recognises_each_storing_call(self, source):
        assert "stores" in self._verdicts(source)

    @pytest.mark.parametrize(
        "source",
        [
            "workspace.assets.create(asset='x')",
            "request.user.assets.get_or_create(asset='x')",
            "manager.create(asset='x')",
            "apps.get_model('db', 'FileAsset').objects.bulk_create(rows)",
        ],
    )
    def test_a_create_on_an_object_the_scan_cannot_resolve_counts(self, source):
        assert "unresolved" in self._verdicts(source)

    @pytest.mark.parametrize(
        "source",
        [
            # A name is not enough when the object is known: these are not FileAsset.
            "Workspace.objects.create(name='x')",
            "Workspace.objects.filter(a=1).update_or_create(name='x')",
            "Workspace.objects.get(slug='x').members.create(member=m)",
            "FileAsset.objects.filter(asset='x').first()",
            # A save or update that leaves the FileField alone.
            "FileAsset.objects.get(pk=1).save(update_fields=['is_deleted', 'deleted_at'])",
            "IssueAttachment.objects.get(pk=1).save(update_fields=('attributes',))",
            "FileAsset.objects.filter(pk=1).update(is_uploaded=True)",
            "FileAsset.objects.filter(pk=1).update(**{'is_uploaded': True})",
            "FileAsset.objects.bulk_update(rows, ['is_deleted', 'deleted_at'])",
            "Issue.objects.get(pk=1).save()",
            # A related manager known to create something else.
            "workspace.members.create(member=m)",
            "S3Storage().generate_presigned_url(object_name='x')",
        ],
    )
    def test_the_scan_ignores_calls_that_store_nothing(self, source):
        assert self._verdicts(source) == set()

    @staticmethod
    def _verdicts(source):
        from plane.bgtasks.export_task import upload_to_s3
        from plane.db.models import Workspace
        from plane.ext.utils.import_storage import ImportSourceStorage, upload_import_source
        from plane.utils.file_asset_upload import save_validated_multipart_asset

        namespace = {
            "ImportSourceStorage": ImportSourceStorage,
            "upload_import_source": upload_import_source,
            "upload_to_s3": upload_to_s3,
            "FileAsset": FileAsset,
            "IssueAttachment": IssueAttachment,
            "Issue": Issue,
            "AliasedAsset": AliasedAsset,
            "S3Storage": S3Storage,
            "Workspace": Workspace,
            "_OverridingStorage": _OverridingStorage,
            "_AssetSerializer": _AssetSerializer,
            "_AttachmentSerializer": _AttachmentSerializer,
            "save_validated_multipart_asset": save_validated_multipart_asset,
        }
        calls = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]
        return {_call_stores(node, None, namespace) for node in calls} - {None}

    def test_the_scan_reaches_the_import_source_and_export_stores(self):
        """The Execute step stores the Todoist source; Preview and cancel store nothing."""
        from plane.app.views.exporter.base import ExportIssuesEndpoint
        from plane.ext.views.import_job import (
            ImportJobCancelEndpoint,
            TodoistImportEndpoint,
            TodoistImportPreviewEndpoint,
        )

        assert _scan(TodoistImportEndpoint).stores == [
            ("plane.ext.views.import_job.TodoistImportEndpoint", "upload_import_source")
        ]
        assert not _scan(TodoistImportPreviewEndpoint)
        # Cancelling deletes the source through ImportSourceStorage; that is not a store.
        assert not _scan(ImportJobCancelEndpoint)
        # Through the Celery task the view queues.
        assert [callee for _, callee in _scan(ExportIssuesEndpoint).stores] == ["upload_to_s3"]

    def test_the_scan_follows_self_model_helpers_and_bases(self):
        class Base:
            model = FileAsset

            def helper(self):
                return self.model.objects.create(asset="x")

        class View(Base):
            def post(self, request):
                return self.helper()

        assert _stores_files(View)

        class Unrelated:
            model = FileAsset

            def post(self, request):
                return self.model.objects.filter(asset="x").first()

        assert not _stores_files(Unrelated)

    def test_the_scan_follows_a_helper_whose_result_is_used(self):
        class Attribute:
            def post(self, request):
                return _make_asset(request).id

        class Method:
            def post(self, request):
                return _make_asset(request).save()

        assert _stores_files(Attribute)
        assert _stores_files(Method)

    def test_the_scan_sees_through_an_alias(self):
        class ModuleAlias:
            def post(self, request):
                return AliasedAsset.objects.create(asset="x")

        class LocalAlias:
            def post(self, request):
                asset_model = FileAsset
                return asset_model.objects.bulk_create([])

        class LocalStorage:
            def post(self, request):
                from plane.settings.storage import S3Storage as Bucket

                bucket = Bucket(request=request)
                return bucket.copy_object("a", "b")

        assert _stores_files(ModuleAlias)
        assert _stores_files(LocalAlias)
        assert _stores_files(LocalStorage)

    def test_a_name_bound_more_than_once_keeps_every_binding(self):
        class Rebound:
            def post(self, request):
                model = FileAsset
                model = FileAsset
                return model.objects.create(asset="x")

        class EitherModel:
            def post(self, request):
                from plane.db.models import Workspace

                if request.data:
                    model = Workspace
                else:
                    model = FileAsset
                return model.objects.create(name="x")

        class Neither:
            def post(self, request):
                from plane.db.models import Workspace

                if request.data:
                    model = Workspace
                else:
                    model = Workspace
                return model.objects.create(name="x")

        assert _stores_files(Rebound)
        assert _stores_files(EitherModel)
        assert not _stores_files(Neither)

    def test_the_scan_sees_a_related_manager(self):
        class Reverse:
            def post(self, request):
                workspace = request.user.workspace
                return workspace.assets.create(asset="x")

        class Helper:
            def post(self, request):
                return _stores_in_storage(request.storage, "key")

        class Members:
            def post(self, request):
                return request.workspace.members.create(member=request.user)

        assert _stores_files(Reverse)
        assert _stores_files(Helper)
        assert not _stores_files(Members)

    def test_a_file_asset_serializer_save_stores(self):
        class Explicit:
            def post(self, request):
                serializer = _AssetSerializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                return serializer.save()

        class FromTheView:
            serializer_class = _AssetSerializer

            def post(self, request):
                serializer = self.get_serializer(data=request.data)
                return serializer.save()

        assert _stores_files(Explicit)
        assert _stores_files(FromTheView)

    def test_super_and_cls_resolve_to_the_class(self):
        class ViaSuper:
            def post(self, request):
                return _SuperAssetSerializer().create({})

        assert [callee for _, callee in _scan(ViaSuper).stores] == ["super().create"]

        class Factory:
            # `cls` inside a classmethod reached through `self`.
            model = FileAsset

            @classmethod
            def make(cls):
                return cls.model.objects.create(asset="x")

            def post(self, request):
                return self.make()

        assert _stores_files(Factory)

    def test_a_dynamic_callee_is_reported(self):
        class Dynamic:
            def post(self, request):
                return getattr(self, request.data["handler"])(request)

        assert _scan(Dynamic).dynamic == [(_where(Dynamic), "getattr(self, request.data['handler'])")]

    def test_reaching_the_scan_depth_is_reported_not_passed(self, monkeypatch):
        class Deep:
            def post(self, request):
                return _scan_depth_one()

        assert _stores_files(Deep)
        monkeypatch.setattr(sys.modules[__name__], "SCAN_DEPTH", 1)
        result = _scan(Deep)
        assert not result
        assert result.truncated == [f"{__name__}._scan_depth_two"]

    def test_a_viewset_create_is_a_creating_view(self):
        from rest_framework import viewsets

        from plane.app.views.base import BaseViewSet

        class AssetViewSet(viewsets.ViewSet):
            def create(self, request):
                return FileAsset.objects.create(asset="x")

        assert not hasattr(AssetViewSet, "post")
        assert _creates(AssetViewSet)
        assert _stores_files(AssetViewSet)
        # POST reaches `create` through the route's action map.
        callback = AssetViewSet.as_view({"get": "list", "post": "create"})
        assert _post_handlers(AssetViewSet, callback) == {"create"}
        assert _post_handlers(AssetViewSet, AssetViewSet.as_view({"get": "list"})) == set()
        # Without the mixin the scan reports it; with it, POST to `create` spends the budget.
        assert not _spends_upload_budget(AssetViewSet, {"create"})

        class ThrottledAssetViewSet(AssetUploadThrottleMixin, BaseViewSet):
            model = FileAsset

            def create(self, request):
                return FileAsset.objects.create(asset="x")

        assert _spends_upload_budget(ThrottledAssetViewSet, {"create"})
        assert _post_upload_throttles(ThrottledAssetViewSet, "create")
