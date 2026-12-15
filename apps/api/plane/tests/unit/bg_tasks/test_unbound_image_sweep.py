# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The unbound-image sweep (FORK.md row 243)."""

import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from plane.bgtasks.file_asset_task import delete_unbound_images
from plane.db.models import (
    Description,
    DescriptionVersion,
    DraftIssue,
    FileAsset,
    Issue,
    IssueComment,
    IssueDescriptionVersion,
    Page,
    PageVersion,
    Project,
    Sticky,
    Workspace,
)
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION
from plane.utils.unbound_assets import (
    UNBOUND_IMAGE_RETENTION,
    UnboundImageSweepError,
    reference_columns,
    sweep_unbound_images,
)

OLD = UNBOUND_IMAGE_RETENTION + timedelta(days=1)


@pytest.fixture
def project(workspace):
    return Project.objects.create(name="Sweep", identifier="SWEEP", workspace=workspace)


@pytest.fixture
def storage():
    with patch("plane.utils.unbound_assets.S3Storage") as storage_class:
        storage_class.return_value.delete_files.return_value = True
        yield storage_class.return_value


def unbound_image(workspace, project, *, age=OLD, entity_type="ISSUE_DESCRIPTION", key=None, **fields):
    asset = FileAsset.objects.create(
        workspace=workspace,
        project=project,
        asset=key or f"{workspace.id}/{uuid.uuid4().hex}-pasted.png",
        attributes={"name": "pasted.png", "type": "image/png", "size": 100},
        size=100,
        entity_type=entity_type,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
        **fields,
    )
    FileAsset.all_objects.filter(pk=asset.pk).update(created_at=timezone.now() - age)
    return asset


def embed(asset):
    return f'<p>x</p><image-component src="{asset.id}"></image-component>'


def exists(asset):
    return FileAsset.all_objects.filter(pk=asset.pk).exists()


def _work_item(workspace, project, **fields):
    return Issue.objects.create(name="Item", workspace=workspace, project=project, **fields)


def _page(workspace, user, **fields):
    return Page.objects.create(name="Page", workspace=workspace, owned_by=user, **fields)


# Each place a reference may live; every one keeps the image.
def ref_work_item(asset, workspace, project, user):
    _work_item(workspace, project, description_html=embed(asset))


def ref_soft_deleted_work_item(asset, workspace, project, user):
    item = _work_item(workspace, project, description_html=embed(asset))
    Issue.all_objects.filter(pk=item.pk).update(deleted_at=timezone.now())


def ref_archived_work_item(asset, workspace, project, user):
    item = _work_item(workspace, project, description_html=embed(asset))
    Issue.all_objects.filter(pk=item.pk).update(archived_at=timezone.now().date())


def ref_work_item_history(asset, workspace, project, user):
    item = _work_item(workspace, project)
    IssueDescriptionVersion.objects.create(
        issue=item, workspace=workspace, project=project, owned_by=user, description_html=embed(asset)
    )


def ref_live_work_item(asset, workspace, project, user):
    _work_item(workspace, project, description_binary=b"\x01yjs" + str(asset.id).encode() + b"\x00")


def ref_draft(asset, workspace, project, user):
    DraftIssue.objects.create(name="Draft", workspace=workspace, project=project, description_html=embed(asset))


def ref_soft_deleted_draft(asset, workspace, project, user):
    draft = DraftIssue.objects.create(name="Draft", workspace=workspace, project=project, description_html=embed(asset))
    DraftIssue.all_objects.filter(pk=draft.pk).update(deleted_at=timezone.now())


def ref_comment(asset, workspace, project, user):
    item = _work_item(workspace, project)
    IssueComment.all_objects.bulk_create(
        [IssueComment(issue=item, workspace=workspace, project=project, actor=user, comment_html=embed(asset))]
    )


def ref_soft_deleted_comment(asset, workspace, project, user):
    item = _work_item(workspace, project)
    IssueComment.all_objects.bulk_create(
        [
            IssueComment(
                issue=item,
                workspace=workspace,
                project=project,
                actor=user,
                comment_html=embed(asset),
                deleted_at=timezone.now(),
            )
        ]
    )


def ref_comment_history(asset, workspace, project, user):
    description = Description.objects.create(workspace=workspace)
    DescriptionVersion.objects.create(workspace=workspace, description=description, description_html=embed(asset))


def ref_page(asset, workspace, project, user):
    _page(workspace, user, description_html=embed(asset))


def ref_soft_deleted_page(asset, workspace, project, user):
    page = _page(workspace, user, description_html=embed(asset))
    Page.all_objects.filter(pk=page.pk).update(deleted_at=timezone.now())


def ref_page_history(asset, workspace, project, user):
    page = _page(workspace, user)
    PageVersion.objects.create(workspace=workspace, page=page, owned_by=user, description_html=embed(asset))


def ref_live_page(asset, workspace, project, user):
    """Only the collaborative document's stored Yjs state embeds it."""
    _page(workspace, user, description_binary=b"\x07image-component\x03src" + str(asset.id).encode())


def ref_page_json(asset, workspace, project, user):
    _page(workspace, user, description_json={"content": [{"type": "imageComponent", "attrs": {"src": str(asset.id)}}]})


def ref_sticky(asset, workspace, project, user):
    Sticky.objects.create(workspace=workspace, owner=user, description_html=embed(asset))


def ref_upper_case(asset, workspace, project, user):
    _work_item(workspace, project, description_html=f'<image-component src="{str(asset.id).upper()}">')


REFERENCES = [
    ref_work_item,
    ref_soft_deleted_work_item,
    ref_archived_work_item,
    ref_work_item_history,
    ref_live_work_item,
    ref_draft,
    ref_soft_deleted_draft,
    ref_comment,
    ref_soft_deleted_comment,
    ref_comment_history,
    ref_page,
    ref_soft_deleted_page,
    ref_page_history,
    ref_live_page,
    ref_page_json,
    ref_sticky,
    ref_upper_case,
]


@pytest.mark.unit
@pytest.mark.django_db
class TestUnboundImageSweep:
    @pytest.mark.parametrize("entity_type", ["ISSUE_DESCRIPTION", "DRAFT_ISSUE_DESCRIPTION", "COMMENT_DESCRIPTION"])
    def test_an_old_unbound_image_nothing_embeds_is_swept(self, entity_type, storage, workspace, project):
        asset = unbound_image(workspace, project, entity_type=entity_type)
        key = asset.asset.name

        assert sweep_unbound_images() == 1

        assert not exists(asset)
        storage.delete_files.assert_called_once_with([key])

    def test_a_deleted_unbound_image_is_swept_too(self, storage, workspace, project):
        asset = unbound_image(workspace, project)
        FileAsset.objects.filter(pk=asset.pk).update(is_deleted=True, deleted_at=timezone.now())

        assert sweep_unbound_images() == 1
        assert not exists(asset)

    @pytest.mark.parametrize("reference", REFERENCES, ids=lambda f: f.__name__.removeprefix("ref_"))
    def test_an_image_something_embeds_is_kept(self, reference, storage, workspace, project, create_user):
        asset = unbound_image(workspace, project)
        reference(asset, workspace, project, create_user)

        assert sweep_unbound_images() == 0

        assert exists(asset)
        storage.delete_files.assert_not_called()

    def test_an_image_is_swept_once_its_soft_deleted_record_is_hard_deleted(
        self, storage, workspace, project, create_user
    ):
        """Restore: a soft-deleted record is kept for ``HARD_DELETE_AFTER_DAYS``
        and keeps its images; when ``hard_delete`` removes it, they go too."""
        asset = unbound_image(workspace, project)
        ref_soft_deleted_page(asset, workspace, project, create_user)
        assert sweep_unbound_images() == 0

        Page.all_objects.filter(workspace=workspace).delete()

        assert sweep_unbound_images() == 1
        assert not exists(asset)

    def test_a_recent_unbound_image_is_kept(self, storage, workspace, project):
        """It may belong to a dialog or a live document not saved yet."""
        asset = unbound_image(workspace, project, age=UNBOUND_IMAGE_RETENTION - timedelta(hours=1))

        assert sweep_unbound_images() == 0
        assert exists(asset)

    def test_bound_images_and_other_kinds_are_never_candidates(self, storage, workspace, project, create_user):
        item = _work_item(workspace, project)
        page = _page(workspace, create_user)
        kept = [
            unbound_image(workspace, project, issue=item),
            unbound_image(workspace, project, entity_type="PAGE_DESCRIPTION", page=page),
            unbound_image(workspace, project, entity_type="COMMENT_DESCRIPTION", issue=item),
            unbound_image(workspace, project, entity_type="ISSUE_ATTACHMENT"),
            unbound_image(workspace, project, entity_type="PAGE_DESCRIPTION"),
            unbound_image(workspace, project, entity_type="PROJECT_COVER"),
        ]
        pending = unbound_image(workspace, project)
        FileAsset.objects.filter(pk=pending.pk).update(is_uploaded=False)
        kept.append(pending)

        assert sweep_unbound_images() == 0
        assert all(exists(asset) for asset in kept)

    def test_an_embed_in_another_workspace_does_not_keep_it(self, storage, workspace, project, create_user):
        """An image is read only in its own workspace; an embed elsewhere never renders it."""
        asset = unbound_image(workspace, project)
        other = Workspace.objects.create(name="Other", owner=create_user, slug="other-sweep")
        _page(other, create_user, description_html=embed(asset))

        assert sweep_unbound_images() == 1

    def test_a_failed_storage_delete_keeps_the_rows(self, storage, workspace, project):
        asset = unbound_image(workspace, project)
        storage.delete_files.return_value = False

        with pytest.raises(UnboundImageSweepError):
            sweep_unbound_images()

        assert exists(asset)

    def test_a_shared_object_key_stays_in_storage(self, storage, workspace, project, create_user):
        asset = unbound_image(workspace, project)
        unbound_image(workspace, project, entity_type="ISSUE_ATTACHMENT", key=asset.asset.name)

        assert sweep_unbound_images() == 1
        storage.delete_files.assert_not_called()

    def test_every_batch_is_examined(self, storage, workspace, project, create_user):
        """Images that stay never block the ones behind them."""
        embedded = [unbound_image(workspace, project) for _ in range(3)]
        for asset in embedded:
            ref_work_item(asset, workspace, project, create_user)
        loose = [unbound_image(workspace, project) for _ in range(3)]

        assert sweep_unbound_images(batch_size=2) == 3
        assert all(exists(asset) for asset in embedded)
        assert not any(exists(asset) for asset in loose)

    def test_the_task_runs_the_sweep(self, storage, workspace, project):
        unbound_image(workspace, project)
        assert delete_unbound_images() == 1


@pytest.mark.unit
def test_the_reference_search_covers_every_description_table():
    tables = {(model._meta.db_table, field.column) for model, field in reference_columns()}
    for expected in [
        ("issues", "description_html"),
        ("issues", "description_binary"),
        ("issue_description_versions", "description_html"),
        ("draft_issues", "description_html"),
        ("issue_comments", "comment_html"),
        ("descriptions", "description_html"),
        ("description_versions", "description_binary"),
        ("pages", "description_html"),
        ("pages", "description_binary"),
        ("page_versions", "description_html"),
        ("page_versions", "description_binary"),
        ("stickies", "description_html"),
    ]:
        assert expected in tables


@pytest.mark.unit
def test_the_sweep_is_scheduled():
    from plane.celery import app

    tasks = {entry["task"] for entry in app.conf.beat_schedule.values()}
    assert "plane.bgtasks.file_asset_task.delete_unbound_images" in tasks
