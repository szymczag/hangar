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
import re
import sys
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
from plane.throttles.asset import AssetRateThrottle, AssetUploadRateThrottle, AssetUploadThrottleMixin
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


def _duplicate_page(client, setup, page):
    with (
        mock.patch("plane.app.views.page.base.page_transaction.delay"),
        mock.patch("plane.app.views.page.base.copy_s3_objects_of_description_and_assets.delay"),
    ):
        return client.post(
            f"/api/workspaces/{setup['workspace'].slug}/projects/{setup['project'].id}/pages/{page.id}/duplicate/",
            {},
            format="json",
        )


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

    def test_a_page_larger_than_the_budget_spends_all_of_it_and_is_allowed(self, setup):
        page = _page(setup, [uuid4() for _ in range(5)])
        with mock.patch.object(AssetUploadRateThrottle, "rate", "3/minute", create=True):
            assert _duplicate_page(setup["session"], setup, page).status_code == status.HTTP_201_CREATED
            assert len(cache.get(_key(setup["user"]))) == 3
            assert _duplicate_page(setup["session"], setup, page).status_code == 429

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


# Views whose POST stores files although they are not upload endpoints, each with
# the per-user budget that bounds it instead.
SERVER_SIDE_COPY_ALLOWLIST = {
    # Own per-user (PROJECT_DUPLICATE_USER_RATE, 10/hour) and per-workspace
    # throttles; copies the cover and the work item description images of a
    # project the caller administers.
    "plane.ext.views.project_copy.ProjectDuplicateEndpoint",
    # Re-queues the one failed job of a duplicate already charged above;
    # project administrators only, and only while the job is FAILED. The job
    # skips work items it already copied, so a retry stores no second copy.
    "plane.ext.views.project_copy.ProjectCopyRetryEndpoint",
}

STORING_CALLS = (
    "FileAsset.objects.create",
    "generate_presigned_post",
    "save_validated_multipart_asset",
    "duplicate_file_asset",
    "copy_s3_objects_of_description_and_assets",
    "copy_project_work_items",
)


def _routed_view_classes():
    found = set()

    def walk(patterns):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns)
            elif isinstance(pattern, URLPattern):
                view = getattr(pattern.callback, "view_class", None) or getattr(pattern.callback, "cls", None)
                if view is not None:
                    found.add(view)

    walk(get_resolver().url_patterns)
    return found


def _stores_files(view_class):
    """The class, or a module-level function it calls, makes one of the calls."""
    module_source = inspect.getsource(sys.modules[view_class.__module__])
    if not any(call in module_source for call in STORING_CALLS):
        return False
    class_source = inspect.getsource(view_class)
    if any(call in class_source for call in STORING_CALLS):
        return True
    tree = ast.parse(module_source)
    helpers = {
        node.name: ast.get_source_segment(module_source, node)
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }
    called = set(re.findall(r"\b(\w+)\(", class_source))
    return any(any(call in helpers[name] for call in STORING_CALLS) for name in called & helpers.keys())


@pytest.mark.contract
class TestEveryRoutedStoringViewIsThrottled:
    def test_every_routed_view_that_stores_files_spends_the_upload_budget(self):
        storing = {view for view in _routed_view_classes() if _stores_files(view)}
        names = {f"{view.__module__}.{view.__qualname__}" for view in storing}

        # The scan must find what is known, or it is checking nothing.
        assert {view.__qualname__ for view in CREATE_ENDPOINTS} <= {view.__qualname__ for view in storing}
        # No stale allowlist entry.
        assert SERVER_SIDE_COPY_ALLOWLIST <= names

        unthrottled = sorted(
            f"{view.__module__}.{view.__qualname__}"
            for view in storing
            if f"{view.__module__}.{view.__qualname__}" not in SERVER_SIDE_COPY_ALLOWLIST
            and not (issubclass(view, AssetUploadThrottleMixin) and len(_upload_throttles(view, "POST")) == 1)
        )
        assert unthrottled == []
