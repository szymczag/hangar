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
import inspect
import sys
import textwrap
import time
from unittest import mock
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.test import RequestFactory
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.exceptions import NotAuthenticated
from django.contrib.auth.models import AnonymousUser
from rest_framework import status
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
from plane.ext.views.instance_branding import InstanceLogoEndpoint
from plane.license.models import InstanceAdmin
from plane.space.views.asset import AssetRestoreEndpoint as SpaceAssetRestoreEndpoint
from plane.space.views.asset import EntityAssetEndpoint, EntityBulkAssetEndpoint
from plane.tests.contract.app import test_google_auth as _google_auth
from plane.tests.support.admin_session import authenticate_admin
from plane.throttles.asset import (
    AssetRateThrottle,
    AssetUploadRateThrottle,
    AssetUploadThrottleMixin,
    PageDuplicateRateThrottle,
)
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION

setup_instance = _google_auth.setup_instance

# Every view that creates a FileAsset row (or a presigned upload for one) on POST.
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
            # 4 spent, one left: the next copy of two images is refused.
            assert _duplicate_page(setup["session"], setup, page).status_code == 429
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

    def test_page_duplicates_have_their_own_per_user_rate(self, setup):
        page = _page(setup, [])
        with mock.patch.object(PageDuplicateRateThrottle, "rate", "2/minute", create=True):
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            assert _duplicate_page(setup["session"], setup, page).status_code == 429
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
}

# What stores a file, as the objects themselves rather than their names, so an
# alias (`Asset = FileAsset`), a manager reached another way
# (`FileAsset._base_manager`, `self.model.objects` where `model` is FileAsset) or
# a related manager (`workspace.assets.create(...)`) is recognised.
FILE_ASSET_MANAGER_CALLS = {"create", "bulk_create", "get_or_create", "update_or_create"}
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
SCAN_DEPTH = 8


def _storage_methods():
    from plane.settings.storage import S3Storage

    return [inspect.getattr_static(S3Storage, name) for name in STORAGE_CALLS]


def _storing_functions():
    from plane.utils.file_asset_copy import duplicate_file_asset
    from plane.utils.file_asset_upload import save_validated_multipart_asset

    return [save_validated_multipart_asset, duplicate_file_asset]


def _file_asset_accessors():
    """Names of the related managers that create FileAsset rows (`<obj>.assets`)."""
    from plane.db.models import FileAsset

    names = set()
    for field in FileAsset._meta.get_fields():
        if field.many_to_one and not field.auto_created:
            names.add(field.remote_field.get_accessor_name())
        elif field.many_to_many and field.auto_created:
            names.add(field.field.name)
    return names


def _is_file_asset(model):
    from plane.db.models import FileAsset

    return inspect.isclass(model) and issubclass(model, FileAsset)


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


def _resolve(chain, namespace, owner):
    """The object a name chain refers to, or None when it cannot be known.

    The result of calling a class stands for the class (an instance has its
    methods); a queryset method on a manager stands for the manager. Any other
    call's result is unknown.
    """
    from django.db import models

    if not chain:
        return None
    (head, called), rest = chain[0], chain[1:]
    if head == "self" and owner is not None:
        obj = owner
    elif head in namespace:
        obj = namespace[head]
    else:
        return None
    if called:
        if not inspect.isclass(obj):
            return None
    for name, called in rest:
        if hasattr(obj, "delay") and hasattr(obj, "run"):
            # A Celery task: `.delay(...)` and friends run its body.
            return obj
        if isinstance(obj, (models.Manager, models.QuerySet)) and name in QUERYSET_CHAIN:
            continue
        try:
            if inspect.isclass(obj) and not issubclass(obj, models.Model):
                obj = inspect.getattr_static(obj, name)
            else:
                # A model's managers (`objects`, `_base_manager`) and related
                # descriptors are what plain attribute access returns.
                obj = getattr(obj, name)
        except AttributeError:
            return None
        if isinstance(obj, (staticmethod, classmethod)):
            obj = obj.__func__
        if called and not inspect.isclass(obj):
            return None
    return obj


def _call_stores(call, owner, namespace):
    """Whether one call node stores a FileAsset row or an object.

    The callee is resolved to the real object and compared by identity. Only
    when the object the method is called on cannot be resolved (a local
    variable or a parameter) does the method name decide: a storage method, or
    a manager call on a related manager to FileAsset.
    """
    from django.db import models

    chain = _chain(call.func)
    if not chain:
        return False
    callee = _resolve(chain, namespace, owner)
    if callee is not None:
        if _is_file_asset(callee):
            return True
        if any(callee is known for known in (*_storage_methods(), *_storing_functions())):
            return True
        bound_to = getattr(callee, "__self__", None)
        return (
            isinstance(bound_to, (models.Manager, models.QuerySet))
            and _is_file_asset(bound_to.model)
            and chain[-1][0] in FILE_ASSET_MANAGER_CALLS
        )
    name = chain[-1][0]
    if len(chain) > 1:
        base = _resolve(chain[:-1], namespace, owner)
        if base is not None:
            return name in FILE_ASSET_MANAGER_CALLS and _is_file_asset(_related_manager_model(base))
    if name in STORAGE_CALLS:
        return True
    return len(chain) > 2 and name in FILE_ASSET_MANAGER_CALLS and chain[-2][0] in _file_asset_accessors()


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

    target = getattr(obj, "run", obj) if hasattr(obj, "delay") else obj
    module = getattr(target, "__module__", "") or ""
    if not module.startswith("plane."):
        return None
    if inspect.isclass(target) and issubclass(target, models.Model):
        return None
    if inspect.isclass(target) or inspect.isfunction(target) or inspect.ismethod(target):
        return target
    return None


def _namespace(obj, tree, owner):
    """Module globals, imports made inside the body and plain local aliases."""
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
    # `Asset = FileAsset` or `storage = S3Storage(...)` in the body. A name bound
    # to different objects is left unresolved, so its method names decide.
    bindings = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            chain = _chain(node.value)
            value = _resolve(chain, namespace, owner) if chain else None
            bindings.setdefault(node.targets[0].id, []).append(value)
    for name, values in bindings.items():
        if len(values) == 1 and values[0] is not None:
            namespace[name] = values[0]
        else:
            namespace.pop(name, None)
    return namespace


def _stores_files(view_class):
    """Whether the view, or anything it references transitively, stores a file.

    Scans every application class in the view's MRO, then follows the names each
    scanned body references (module globals, imports made inside the body,
    ``self`` attributes, Celery tasks through ``run``) up to SCAN_DEPTH levels.
    """
    pending = [(klass, view_class, 0) for klass in view_class.__mro__ if _scannable(klass)]
    visited = set()
    while pending:
        obj, owner, depth = pending.pop()
        if obj in visited or depth > SCAN_DEPTH:
            continue
        visited.add(obj)
        tree = _source_tree(obj)
        if tree is None:
            continue
        next_owner = obj if inspect.isclass(obj) else owner
        namespace = _namespace(obj, tree, next_owner)
        # Follow only whole references: `Other.helper` means the helper, not
        # every method of `Other`.
        inner = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        inner |= {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _call_stores(node, next_owner, namespace):
                return True
            if isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in inner:
                chain = _chain(node)
                if not chain:
                    continue
                target = _scannable(_resolve(chain, namespace, next_owner))
                if target is not None and target not in visited:
                    pending.append((target, next_owner if chain[0][0] == "self" else None, depth + 1))
            elif isinstance(node, ast.Call) and id(node) not in inner:
                # `helper(...)`, `Other.method(...)`, `Task.delay(...)`: the callee.
                chain = _chain(node.func)
                if not chain:
                    continue
                target = _scannable(_resolve(chain, namespace, next_owner))
                if target is not None and target not in visited:
                    pending.append((target, next_owner if chain[0][0] == "self" else None, depth + 1))
    return False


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
    """Every routed view class, with the handlers POST reaches it through."""
    found = {}

    def walk(patterns):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns)
            elif isinstance(pattern, URLPattern):
                view = getattr(pattern.callback, "view_class", None) or getattr(pattern.callback, "cls", None)
                if view is not None:
                    found.setdefault(view, set()).update(_post_handlers(view, pattern.callback))

    walk(get_resolver().url_patterns)
    return found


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


@pytest.mark.contract
class TestEveryRoutedStoringViewIsThrottled:
    def test_every_routed_view_whose_post_stores_files_spends_the_upload_budget(self):
        routed = _routed_post_handlers()
        storing = {
            view: handlers for view, handlers in routed.items() if _creates(view, handlers) and _stores_files(view)
        }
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
            "workspace.assets.create(asset='x')",
            "request.user.assets.get_or_create(asset='x')",
            "Workspace.assets.create(asset='x')",
            "save_validated_multipart_asset(request)",
        ],
    )
    def test_the_scan_recognises_each_storing_call(self, source):
        from plane.db.models import Workspace
        from plane.settings.storage import S3Storage
        from plane.utils.file_asset_upload import save_validated_multipart_asset

        namespace = {
            "FileAsset": FileAsset,
            "AliasedAsset": AliasedAsset,
            "S3Storage": S3Storage,
            "Workspace": Workspace,
            "save_validated_multipart_asset": save_validated_multipart_asset,
        }
        calls = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]
        assert any(_call_stores(node, None, namespace) for node in calls)

    @pytest.mark.parametrize(
        "source",
        [
            # A name is not enough when the object is known: these are not FileAsset.
            "Workspace.objects.create(name='x')",
            "Workspace.objects.filter(a=1).update_or_create(name='x')",
            "FileAsset.objects.filter(asset='x').first()",
            "workspace.members.create(member=m)",
            "S3Storage().generate_presigned_url(object_name='x')",
        ],
    )
    def test_the_scan_ignores_calls_that_store_nothing(self, source):
        from plane.db.models import Workspace
        from plane.settings.storage import S3Storage

        namespace = {"FileAsset": FileAsset, "S3Storage": S3Storage, "Workspace": Workspace}
        calls = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]
        assert not any(_call_stores(node, None, namespace) for node in calls)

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
