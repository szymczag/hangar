# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""An image pasted into the create work item or create intake item dialog.

The work item has no id while the dialog is open, and the asset API refuses an
empty ``entity_identifier`` with 400: an asset must name an existing record. The
dialog therefore uploads the image without naming any entity. It is held as the
uploader's pending image of the URL project, read only by them, and the bulk
association binds it to the work item (or draft) once that exists.

That binding is where an asset could be moved onto a record its uploader may not
write, so it fails closed unless the caller uploaded every image, may edit the
target, can see it, and each image is pending in the target's own project (or
already belongs to the target).
"""

from datetime import timedelta
from unittest import mock
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.app.views.asset.v2 import ProjectAssetEndpoint, ProjectBulkAssetEndpoint
from plane.db.models import DraftIssue, FileAsset, Issue, Project, ProjectMember, User, WorkspaceMember
from plane.throttles.asset import AssetUploadRateThrottle
from plane.utils.file_asset_copy import copyable_asset
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION

S3_STORAGE_PATH = "plane.app.views.asset.v2.S3Storage"
UPLOAD_URL = "/api/assets/v2/workspaces/{slug}/projects/{project_id}/"
BULK_URL = "/api/assets/v2/workspaces/{slug}/projects/{project_id}/{entity_id}/bulk/"
DUPLICATE_URL = "/api/assets/v2/workspaces/{slug}/duplicate-assets/{asset_id}/"
CHECK_URL = "/api/assets/v2/workspaces/{slug}/check/{asset_id}/"
PROJECT_READ_URL = "/api/assets/v2/workspaces/{slug}/projects/{project_id}/{asset_id}/"

DESCRIPTION = FileAsset.EntityTypeContext.ISSUE_DESCRIPTION
DRAFT_DESCRIPTION = FileAsset.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION


def _user(role, workspace, *projects):
    user = User.objects.create(email=f"u-{uuid4().hex[:8]}@plane.so", username=uuid4().hex)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    for project in projects:
        ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=role, is_active=True)
    return user


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _issue(project, author, name="Work item"):
    issue = Issue(name=name, project=project, workspace=project.workspace)
    issue.save(created_by_id=author.id)
    return issue


def _draft(project, author, name="Draft"):
    draft = DraftIssue(name=name, project=project, workspace=project.workspace)
    draft.save(created_by_id=author.id)
    return draft


@pytest.fixture
def setup(db, workspace, create_user):
    project = Project.objects.create(name="Alpha", identifier="ALP", workspace=workspace, created_by=create_user)
    other_project = Project.objects.create(name="Beta", identifier="BET", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20)
    ProjectMember.objects.create(workspace=workspace, project=other_project, member=create_user, role=20)
    return {
        "workspace": workspace,
        "admin": create_user,
        "project": project,
        "other_project": other_project,
        "writer": _user(15, workspace, project, other_project),
        "other": _user(15, workspace, project, other_project),
    }


def _upload(client, workspace, project, **data):
    payload = {"name": "pasted.png", "type": "image/png", "size": 2048, **data}
    with mock.patch(S3_STORAGE_PATH) as storage:
        storage.return_value.generate_presigned_post.return_value = {"url": "https://s3.test/", "fields": {}}
        return client.post(UPLOAD_URL.format(slug=workspace.slug, project_id=project.id), payload, format="json")


def _pending_image(user, setup, project=None, entity_type=DESCRIPTION):
    """Upload an image as the create dialog does and mark it uploaded, as completion would."""
    response = _upload(_client(user), setup["workspace"], project or setup["project"], entity_type=entity_type)
    assert response.status_code == status.HTTP_200_OK, response.data
    asset = FileAsset.objects.get(id=response.data["asset_id"])
    asset.is_uploaded = True
    asset.save(update_fields=["is_uploaded"])
    return asset


def _bind(user, setup, entity_id, asset_ids, project=None):
    project = project or setup["project"]
    return _client(user).post(
        BULK_URL.format(slug=setup["workspace"].slug, project_id=project.id, entity_id=entity_id),
        {"asset_ids": [str(asset_id) for asset_id in asset_ids]},
        format="json",
    )


def _reads(user, setup, asset):
    return _client(user).get(CHECK_URL.format(slug=setup["workspace"].slug, asset_id=asset.id)).data["exists"]


def _restricted_guest(setup):
    """A GUEST of a project with guest_view_all_features off (the default)."""
    return _user(5, setup["workspace"], setup["project"])


def _assert_pending(asset):
    asset.refresh_from_db()
    assert asset.issue_id is None
    assert asset.draft_issue_id is None
    assert asset.comment_id is None


@pytest.mark.contract
@pytest.mark.django_db
class TestCreateDialogImageUpload:
    def test_an_empty_identifier_is_still_refused(self, setup):
        """The request the dialogs used to send, and the 400 it got."""
        response = _upload(
            _client(setup["writer"]),
            setup["workspace"],
            setup["project"],
            entity_type=DESCRIPTION,
            entity_identifier="",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "entity_identifier" in response.data["error"]
        assert not FileAsset.objects.exists()

    @pytest.mark.parametrize("entity_type", [DESCRIPTION, DRAFT_DESCRIPTION])
    def test_an_image_for_a_new_record_uploads_without_an_entity(self, setup, entity_type):
        response = _upload(_client(setup["writer"]), setup["workspace"], setup["project"], entity_type=entity_type)

        assert response.status_code == status.HTTP_200_OK, response.data
        asset = FileAsset.objects.get(id=response.data["asset_id"])
        assert asset.project_id == setup["project"].id
        assert asset.created_by_id == setup["writer"].id
        assert asset.entity_type == entity_type
        _assert_pending(asset)

    @pytest.mark.parametrize(
        "entity_type",
        [
            FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
            FileAsset.EntityTypeContext.COMMENT_DESCRIPTION,
            FileAsset.EntityTypeContext.PAGE_DESCRIPTION,
            FileAsset.EntityTypeContext.PROJECT_COVER,
        ],
    )
    def test_other_entity_types_still_need_a_target(self, setup, entity_type):
        response = _upload(_client(setup["writer"]), setup["workspace"], setup["project"], entity_type=entity_type)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not FileAsset.objects.exists()

    def test_a_non_member_of_the_project_cannot_upload(self, setup):
        outsider = _user(15, setup["workspace"], setup["other_project"])

        response = _upload(_client(outsider), setup["workspace"], setup["project"], entity_type=DESCRIPTION)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not FileAsset.objects.exists()

    def test_a_pending_image_is_read_only_by_its_uploader(self, setup):
        asset = _pending_image(setup["writer"], setup)
        guest = _restricted_guest(setup)

        assert _reads(setup["writer"], setup, asset) is True
        assert _reads(setup["other"], setup, asset) is False
        assert _reads(setup["admin"], setup, asset) is False
        assert _reads(guest, setup, asset) is False
        with mock.patch(S3_STORAGE_PATH):
            response = _client(setup["other"]).get(
                PROJECT_READ_URL.format(slug=setup["workspace"].slug, project_id=setup["project"].id, asset_id=asset.id)
            )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_the_image_is_bound_to_the_work_item_once_it_is_created(self, setup):
        asset = _pending_image(setup["writer"], setup)
        issue = _issue(setup["project"], setup["writer"])

        response = _bind(setup["writer"], setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_204_NO_CONTENT
        asset.refresh_from_db()
        assert asset.issue_id == issue.id
        assert asset.project_id == setup["project"].id
        # Bound, it is read under the work item's rule like any description image.
        assert _reads(setup["other"], setup, asset) is True

    def test_binding_again_to_the_same_work_item_is_harmless(self, setup):
        asset = _pending_image(setup["writer"], setup)
        issue = _issue(setup["project"], setup["writer"])
        assert _bind(setup["writer"], setup, issue.id, [asset.id]).status_code == status.HTTP_204_NO_CONTENT

        response = _bind(setup["writer"], setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_204_NO_CONTENT
        asset.refresh_from_db()
        assert asset.issue_id == issue.id

    def test_a_member_may_bind_to_a_work_item_someone_else_created(self, setup):
        """Members may edit any work item of their project, so they may add images to it."""
        asset = _pending_image(setup["writer"], setup)
        issue = _issue(setup["project"], setup["other"])

        response = _bind(setup["writer"], setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_204_NO_CONTENT

    def test_a_guest_binds_to_the_intake_work_item_they_created(self, setup):
        """Intake creation is open to guests; the work item it creates is theirs."""
        guest = _restricted_guest(setup)
        asset = _pending_image(guest, setup)
        issue = _issue(setup["project"], guest, "Intake request")

        response = _bind(guest, setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_204_NO_CONTENT
        asset.refresh_from_db()
        assert asset.issue_id == issue.id

    def test_another_users_image_cannot_be_bound(self, setup):
        asset = _pending_image(setup["other"], setup)
        issue = _issue(setup["project"], setup["writer"])

        response = _bind(setup["writer"], setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        _assert_pending(asset)

    def test_a_workspace_admin_cannot_bind_another_users_image(self, setup):
        asset = _pending_image(setup["writer"], setup)
        issue = _issue(setup["project"], setup["admin"])

        response = _bind(setup["admin"], setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        _assert_pending(asset)

    def test_an_image_of_another_project_cannot_be_bound(self, setup):
        asset = _pending_image(setup["writer"], setup, project=setup["other_project"])
        issue = _issue(setup["project"], setup["writer"])

        through_target = _bind(setup["writer"], setup, issue.id, [asset.id])
        through_source = _bind(setup["writer"], setup, issue.id, [asset.id], project=setup["other_project"])

        assert through_target.status_code == status.HTTP_404_NOT_FOUND
        assert through_source.status_code == status.HTTP_404_NOT_FOUND
        asset.refresh_from_db()
        assert asset.project_id == setup["other_project"].id
        _assert_pending(asset)

    def test_a_hidden_work_item_cannot_take_an_image(self, setup):
        guest = _restricted_guest(setup)
        asset = _pending_image(guest, setup)
        hidden = _issue(setup["project"], setup["writer"])

        response = _bind(guest, setup, hidden.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        _assert_pending(asset)

    def test_a_guest_cannot_bind_to_a_work_item_they_did_not_create(self, setup):
        """Even a guest who may see every work item may only edit their own."""
        setup["project"].guest_view_all_features = True
        setup["project"].save(update_fields=["guest_view_all_features"])
        guest = _user(5, setup["workspace"], setup["project"])
        asset = _pending_image(guest, setup)
        issue = _issue(setup["project"], setup["writer"])

        response = _bind(guest, setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        _assert_pending(asset)

    def test_an_image_bound_to_one_work_item_cannot_be_moved_to_another(self, setup):
        asset = _pending_image(setup["writer"], setup)
        first = _issue(setup["project"], setup["writer"], "First")
        second = _issue(setup["project"], setup["writer"], "Second")
        assert _bind(setup["writer"], setup, first.id, [asset.id]).status_code == status.HTTP_204_NO_CONTENT

        response = _bind(setup["writer"], setup, second.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        asset.refresh_from_db()
        assert asset.issue_id == first.id

    def test_one_foreign_image_fails_the_whole_binding(self, setup):
        own = _pending_image(setup["writer"], setup)
        foreign = _pending_image(setup["other"], setup)
        issue = _issue(setup["project"], setup["writer"])

        response = _bind(setup["writer"], setup, issue.id, [own.id, foreign.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        _assert_pending(own)
        _assert_pending(foreign)

    def test_the_image_is_bound_to_the_callers_new_draft(self, setup):
        asset = _pending_image(setup["writer"], setup, entity_type=DRAFT_DESCRIPTION)
        draft = _draft(setup["project"], setup["writer"], "Draft")

        response = _bind(setup["writer"], setup, draft.id, [asset.id])

        assert response.status_code == status.HTTP_204_NO_CONTENT
        asset.refresh_from_db()
        assert asset.draft_issue_id == draft.id

    def test_a_draft_image_cannot_be_moved_to_another_draft(self, setup):
        asset = _pending_image(setup["writer"], setup, entity_type=DRAFT_DESCRIPTION)
        first = _draft(setup["project"], setup["writer"], "First")
        second = _draft(setup["project"], setup["writer"], "Second")
        assert _bind(setup["writer"], setup, first.id, [asset.id]).status_code == status.HTTP_204_NO_CONTENT

        response = _bind(setup["writer"], setup, second.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        asset.refresh_from_db()
        assert asset.draft_issue_id == first.id

    def test_another_users_draft_cannot_take_an_image(self, setup):
        asset = _pending_image(setup["writer"], setup, entity_type=DRAFT_DESCRIPTION)
        draft = _draft(setup["project"], setup["other"], "Theirs")

        response = _bind(setup["writer"], setup, draft.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        _assert_pending(asset)

    def test_an_image_copied_into_a_new_work_item_is_held_pending(self, setup):
        """Duplicating an image into the dialog names no entity either."""
        source = _pending_image(setup["writer"], setup)
        source.issue = _issue(setup["project"], setup["writer"])
        source.save(update_fields=["issue"])

        with (
            mock.patch(S3_STORAGE_PATH),
            mock.patch("plane.app.views.asset.v2.copyable_asset", return_value=source),
            mock.patch("plane.app.views.asset.v2.duplicate_file_asset", return_value=mock.Mock(id=uuid4())) as copy,
        ):
            response = _client(setup["writer"]).post(
                DUPLICATE_URL.format(slug=setup["workspace"].slug, asset_id=source.id),
                {"entity_type": DESCRIPTION, "project_id": str(setup["project"].id)},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert copy.call_args.kwargs["entity_fields"] == {}
        assert str(copy.call_args.kwargs["project_id"]) == str(setup["project"].id)


DRAFT_TO_ISSUE_URL = "/api/workspaces/{slug}/draft-to-issue/{draft_id}/"
DELETE_URL = "/api/assets/v2/workspaces/{slug}/projects/{project_id}/{asset_id}/"
RESTORE_URL = "/api/assets/v2/workspaces/{slug}/restore/{asset_id}/"


def _legacy_pending(owner, project, entity_type=DESCRIPTION):
    """A pending image row as an upstream create dialog left it when its bind failed."""
    asset = FileAsset(
        attributes={"name": "pasted.png", "type": "image/png", "size": 10},
        asset=f"{project.workspace_id}/{uuid4().hex}-pasted.png",
        size=10,
        workspace=project.workspace,
        project_id=project.id,
        entity_type=entity_type,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
    )
    asset.save(created_by_id=owner.id)
    return asset


def _embedding(asset):
    return f'<p>see</p><image-component src="{asset.id}"></image-component>'


@pytest.mark.contract
@pytest.mark.django_db
class TestCreateDialogSavedAsTheOtherKind:
    """M1: the dialog may save a draft from work item images, or the reverse."""

    def test_work_item_images_bind_to_the_callers_new_draft(self, setup):
        asset = _pending_image(setup["writer"], setup)
        draft = _draft(setup["project"], setup["writer"])

        response = _bind(setup["writer"], setup, draft.id, [asset.id])

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        asset.refresh_from_db()
        assert asset.draft_issue_id == draft.id
        assert asset.issue_id is None
        assert asset.entity_type == DRAFT_DESCRIPTION

    def test_draft_images_bind_to_a_new_work_item(self, setup):
        asset = _pending_image(setup["writer"], setup, entity_type=DRAFT_DESCRIPTION)
        issue = _issue(setup["project"], setup["writer"])

        response = _bind(setup["writer"], setup, issue.id, [asset.id])

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        asset.refresh_from_db()
        assert asset.issue_id == issue.id
        assert asset.entity_type == DESCRIPTION

    def test_work_item_images_do_not_bind_to_another_users_draft(self, setup):
        asset = _pending_image(setup["writer"], setup)
        draft = _draft(setup["project"], setup["other"])

        response = _bind(setup["writer"], setup, draft.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        asset.refresh_from_db()
        assert asset.entity_type == DESCRIPTION
        _assert_pending(asset)

    def test_a_bound_image_is_never_retyped(self, setup):
        asset = _pending_image(setup["writer"], setup)
        issue = _issue(setup["project"], setup["writer"])
        assert _bind(setup["writer"], setup, issue.id, [asset.id]).status_code == status.HTTP_204_NO_CONTENT
        draft = _draft(setup["project"], setup["writer"])

        response = _bind(setup["writer"], setup, draft.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        asset.refresh_from_db()
        assert asset.issue_id == issue.id
        assert asset.draft_issue_id is None

    def test_retyping_keeps_the_project_rule(self, setup):
        asset = _pending_image(setup["writer"], setup, project=setup["other_project"])
        draft = _draft(setup["project"], setup["writer"])

        response = _bind(setup["writer"], setup, draft.id, [asset.id])

        assert response.status_code == status.HTTP_404_NOT_FOUND
        _assert_pending(asset)


@pytest.mark.contract
@pytest.mark.django_db
class TestDraftConversionBindsEmbeddedImages:
    @pytest.fixture(autouse=True)
    def _no_activity(self):
        with (
            mock.patch("plane.app.views.workspace.draft.issue_activity"),
            mock.patch("plane.app.views.workspace.draft.base_host", return_value="http://testserver"),
            mock.patch("plane.db.mixins.soft_delete_related_objects"),
        ):
            yield

    def _convert(self, setup, draft, description_html):
        return _client(setup["writer"]).post(
            DRAFT_TO_ISSUE_URL.format(slug=setup["workspace"].slug, draft_id=draft.id),
            {"name": "Converted", "description_html": description_html},
            format="json",
        )

    def test_the_creators_embedded_pending_images_follow_the_work_item(self, setup):
        own = _legacy_pending(setup["writer"], setup["project"])
        own_draft_kind = _legacy_pending(setup["writer"], setup["project"], DRAFT_DESCRIPTION)
        foreign = _legacy_pending(setup["other"], setup["project"])
        elsewhere = _legacy_pending(setup["writer"], setup["other_project"])
        html = "".join(_embedding(asset) for asset in (own, own_draft_kind, foreign, elsewhere))
        draft = _draft(setup["project"], setup["writer"])
        draft.description_html = html
        draft.save(update_fields=["description_html"])

        response = self._convert(setup, draft, html)

        assert response.status_code == status.HTTP_201_CREATED, response.data
        issue_id = response.data["id"]
        for asset in (own, own_draft_kind):
            asset.refresh_from_db()
            assert str(asset.issue_id) == str(issue_id)
            assert asset.entity_type == DESCRIPTION
        for asset in (foreign, elsewhere):
            _assert_pending(asset)

    def test_images_nothing_embeds_are_left_pending(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        draft = _draft(setup["project"], setup["writer"])

        response = self._convert(setup, draft, "<p>no images</p>")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        _assert_pending(asset)


def _embed_in(record, asset):
    record.description_html = _embedding(asset)
    record.save(update_fields=["description_html", "updated_at"])
    return record


@pytest.mark.contract
@pytest.mark.django_db
class TestLegacyPendingImageReadFallback:
    """M3: a pending image is readable where its uploader shows it, to whoever sees that."""

    def test_an_embed_in_a_work_item_the_uploader_created_is_readable(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        _embed_in(_issue(setup["project"], setup["writer"]), asset)

        assert _reads(setup["other"], setup, asset) is True

    def test_a_planted_embed_in_another_members_work_item_is_not(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        _embed_in(_issue(setup["project"], setup["other"]), asset)

        assert _reads(setup["other"], setup, asset) is False
        assert _reads(setup["admin"], setup, asset) is False

    def test_a_record_last_updated_before_the_image_existed_does_not_count(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        issue = _embed_in(_issue(setup["project"], setup["writer"]), asset)
        Issue.objects.filter(pk=issue.pk).update(updated_at=asset.created_at - timedelta(minutes=1))

        assert _reads(setup["other"], setup, asset) is False

    def test_not_when_the_embedding_work_item_is_hidden_from_the_reader(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        _embed_in(_issue(setup["project"], setup["writer"]), asset)
        guest = _restricted_guest(setup)

        assert _reads(guest, setup, asset) is False

    def test_not_when_the_embedding_work_item_is_in_another_project(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        _embed_in(_issue(setup["other_project"], setup["writer"]), asset)

        assert _reads(setup["other"], setup, asset) is False

    def test_not_when_the_embedding_work_item_is_deleted(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        issue = _embed_in(_issue(setup["project"], setup["writer"]), asset)
        Issue.all_objects.filter(pk=issue.pk).update(deleted_at=timezone.now())

        assert _reads(setup["other"], setup, asset) is False

    def test_not_when_nothing_embeds_it(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])

        assert _reads(setup["other"], setup, asset) is False
        assert _reads(setup["writer"], setup, asset) is True

    def test_drafts_never_count(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        _embed_in(_draft(setup["project"], setup["writer"]), asset)
        _embed_in(_draft(setup["project"], setup["other"]), asset)

        assert _reads(setup["other"], setup, asset) is False

    def test_the_decision_is_cached_per_image_and_reader(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        assert _reads(setup["other"], setup, asset) is False

        _embed_in(_issue(setup["project"], setup["writer"]), asset)
        assert _reads(setup["other"], setup, asset) is False

        cache.delete(f"pending_asset_embed_read:{asset.id}:{setup['other'].id}")
        assert _reads(setup["other"], setup, asset) is True

    def test_copy_paths_follow_the_same_rule(self, setup):
        """Duplication and work item copy resolve sources through copyable_asset."""
        asset = _legacy_pending(setup["writer"], setup["project"])
        workspace = setup["workspace"]
        _embed_in(_issue(setup["project"], setup["other"]), asset)
        assert copyable_asset(asset_id=asset.id, workspace=workspace, actor_id=setup["admin"].id) is None

        _embed_in(_issue(setup["project"], setup["writer"]), asset)
        assert copyable_asset(asset_id=asset.id, workspace=workspace, actor_id=setup["other"].id) == asset


@pytest.mark.contract
@pytest.mark.django_db
class TestBulkWriteRestatesTheClaim:
    def test_a_row_bound_elsewhere_between_check_and_write_fails_the_request(self, setup):
        asset = _pending_image(setup["writer"], setup)
        target = _issue(setup["project"], setup["writer"], "Target")
        elsewhere = _issue(setup["project"], setup["writer"], "Elsewhere")
        original = ProjectBulkAssetEndpoint.work_item_may_claim

        def bound_in_between(**kwargs):
            allowed = original(**kwargs)
            FileAsset.objects.filter(pk=asset.pk).update(issue_id=elsewhere.id)
            return allowed

        with mock.patch.object(ProjectBulkAssetEndpoint, "work_item_may_claim", side_effect=bound_in_between):
            response = _bind(setup["writer"], setup, target.id, [asset.id])

        assert response.status_code == status.HTTP_409_CONFLICT
        asset.refresh_from_db()
        assert asset.issue_id == elsewhere.id

    def test_a_partial_write_rolls_back_the_rest(self, setup):
        first = _pending_image(setup["writer"], setup)
        second = _pending_image(setup["writer"], setup)
        target = _issue(setup["project"], setup["writer"], "Target")
        draft = _draft(setup["project"], setup["writer"])
        original = ProjectBulkAssetEndpoint.work_item_may_claim

        def bound_in_between(**kwargs):
            allowed = original(**kwargs)
            FileAsset.objects.filter(pk=second.pk).update(draft_issue_id=draft.id)
            return allowed

        with mock.patch.object(ProjectBulkAssetEndpoint, "work_item_may_claim", side_effect=bound_in_between):
            response = _bind(setup["writer"], setup, target.id, [first.id, second.id])

        assert response.status_code == status.HTTP_409_CONFLICT
        _assert_pending(first)


@pytest.mark.contract
@pytest.mark.django_db
class TestPendingImageMutationAndDuplication:
    def test_an_admin_cannot_delete_another_users_pending_image(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        url = DELETE_URL.format(slug=setup["workspace"].slug, project_id=setup["project"].id, asset_id=asset.id)

        assert _client(setup["admin"]).delete(url).status_code == status.HTTP_404_NOT_FOUND
        asset.refresh_from_db()
        assert asset.deleted_at is None

        assert _client(setup["writer"]).delete(url).status_code == status.HTTP_204_NO_CONTENT

    def test_an_admin_cannot_restore_another_users_pending_image(self, setup):
        asset = _legacy_pending(setup["writer"], setup["project"])
        FileAsset.objects.filter(id=asset.id).update(is_deleted=True, deleted_at=timezone.now())
        url = RESTORE_URL.format(slug=setup["workspace"].slug, asset_id=asset.id)

        assert _client(setup["admin"]).post(url).status_code == status.HTTP_404_NOT_FOUND
        assert _client(setup["writer"]).post(url).status_code == status.HTTP_204_NO_CONTENT

    def test_another_users_pending_image_cannot_be_duplicated(self, setup):
        source = _legacy_pending(setup["other"], setup["project"])

        with (
            mock.patch(S3_STORAGE_PATH),
            mock.patch("plane.app.views.asset.v2.duplicate_file_asset", return_value=mock.Mock(id=uuid4())) as copy,
        ):
            response = _client(setup["writer"]).post(
                DUPLICATE_URL.format(slug=setup["workspace"].slug, asset_id=source.id),
                {"entity_type": DESCRIPTION, "project_id": str(setup["project"].id)},
                format="json",
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        copy.assert_not_called()


@pytest.mark.contract
def test_new_uploads_are_throttled_per_user():
    view = ProjectAssetEndpoint()
    view.request = mock.Mock(method="POST")
    upload_throttles = [t for t in view.get_throttles() if isinstance(t, AssetUploadRateThrottle)]
    assert len(upload_throttles) == 1

    request = mock.Mock(user=mock.Mock(pk="user-1", is_authenticated=True))
    assert upload_throttles[0].get_cache_key(request, view) == "throttle_asset_upload_user-1"

    view.request = mock.Mock(method="GET")
    assert not any(isinstance(t, AssetUploadRateThrottle) for t in view.get_throttles())
