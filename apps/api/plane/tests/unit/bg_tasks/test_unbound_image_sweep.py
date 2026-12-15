# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The unbound-image sweep (FORK.md row 243)."""

import logging
import re
import threading
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.apps import apps
from django.core.cache import cache
from django.db import connection, connections, models
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from plane.bgtasks.file_asset_task import delete_unbound_images
from plane.db.embedded_images import MAX_SCANNED_CHARS, HoldsEmbeddedUnboundImages, uuid_tokens
from plane.db.models import (
    Description,
    DescriptionVersion,
    DraftIssue,
    FileAsset,
    Issue,
    IssueComment,
    IssueDescriptionVersion,
    Module,
    Page,
    PageVersion,
    Project,
    Sticky,
    Workspace,
)
from plane.ext.models.workshop_template import WorkshopChecklistItem, WorkshopChecklistTemplate
from plane.ext.services import issue_description_copy, project_copy, work_item_copy
from plane.ext.views.workshop_template import _write_items
from plane.utils import unbound_assets
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION
from plane.utils.unbound_assets import (
    CURSOR_KEY,
    RUN_LOCK_KEY,
    UNBOUND_IMAGE_RETENTION,
    UnboundImageSweepError,
    _workspace_path,
    reference_columns,
    sweep_unbound_images,
)

OLD = UNBOUND_IMAGE_RETENTION + timedelta(days=1)


def sweep(**kwargs):
    kwargs.setdefault("mode", "on")
    return sweep_unbound_images(**kwargs)


@pytest.fixture(autouse=True)
def clean_sweep_state():
    cache.delete_many([RUN_LOCK_KEY, CURSOR_KEY])
    yield
    cache.delete_many([RUN_LOCK_KEY, CURSOR_KEY])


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
    _work_item(workspace, project, description_binary=b"\x01\xffyjs" + str(asset.id).encode() + b"\x00\\")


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
    _page(workspace, user, description_binary=b"\x07image-component\x03src\x80" + str(asset.id).encode())


def ref_page_json(asset, workspace, project, user):
    _page(workspace, user, description_json={"content": [{"type": "imageComponent", "attrs": {"src": str(asset.id)}}]})


def ref_sticky(asset, workspace, project, user):
    Sticky.objects.create(workspace=workspace, owner=user, description_html=embed(asset))


def ref_upper_case(asset, workspace, project, user):
    _work_item(workspace, project, description_html=f'<image-component src="{str(asset.id).upper()}">')


def ref_url_form(asset, workspace, project, user):
    url = f"/api/assets/v2/workspaces/{workspace.slug}/projects/{project.id}/{asset.id}/"
    _work_item(workspace, project, description_html=f'<p><img src="{url}"></p>')


def ref_checklist_item(asset, workspace, project, user):
    """A Workshop template's item, copied into a work item's description when
    the template is applied; the table has no ``workspace`` column."""
    template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name=f"T-{uuid.uuid4().hex[:6]}")
    WorkshopChecklistItem.objects.create(template=template, position=1, title="Prepare", description=embed(asset))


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
    ref_url_form,
    ref_checklist_item,
]


@pytest.mark.unit
@pytest.mark.django_db
class TestUnboundImageSweep:
    @pytest.mark.parametrize("entity_type", ["ISSUE_DESCRIPTION", "DRAFT_ISSUE_DESCRIPTION", "COMMENT_DESCRIPTION"])
    def test_an_old_unbound_image_nothing_embeds_is_swept(self, entity_type, storage, workspace, project):
        asset = unbound_image(workspace, project, entity_type=entity_type)
        key = asset.asset.name

        assert sweep()["deleted"] == 1

        assert not exists(asset)
        storage.delete_files.assert_called_once_with([key])

    def test_a_deleted_unbound_image_is_swept_too(self, storage, workspace, project):
        asset = unbound_image(workspace, project)
        FileAsset.objects.filter(pk=asset.pk).update(is_deleted=True, deleted_at=timezone.now())

        assert sweep()["deleted"] == 1
        assert not exists(asset)

    @pytest.mark.parametrize("reference", REFERENCES, ids=lambda f: f.__name__.removeprefix("ref_"))
    def test_an_image_something_embeds_is_kept(self, reference, storage, workspace, project, create_user):
        asset = unbound_image(workspace, project)
        reference(asset, workspace, project, create_user)

        assert sweep()["deleted"] == 0

        assert exists(asset)
        storage.delete_files.assert_not_called()

    def test_an_image_is_swept_once_its_soft_deleted_record_is_hard_deleted(
        self, storage, workspace, project, create_user
    ):
        """A soft-deleted record is kept for ``HARD_DELETE_AFTER_DAYS`` so it
        can be recovered, and keeps its images; when ``hard_delete`` removes
        it, they go too."""
        asset = unbound_image(workspace, project)
        ref_soft_deleted_page(asset, workspace, project, create_user)
        assert sweep()["deleted"] == 0

        Page.all_objects.filter(workspace=workspace).delete()

        assert sweep()["deleted"] == 1
        assert not exists(asset)

    def test_the_retention_boundary(self, storage, workspace, project):
        """An image may belong to a dialog or a live document not saved yet."""
        young = unbound_image(workspace, project, age=UNBOUND_IMAGE_RETENTION - timedelta(minutes=1))
        old = unbound_image(workspace, project, age=UNBOUND_IMAGE_RETENTION + timedelta(minutes=1))

        assert sweep()["deleted"] == 1
        assert exists(young) and not exists(old)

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

        assert sweep()["candidates"] == 0
        assert all(exists(asset) for asset in kept)

    @pytest.mark.parametrize("where", ["page", "checklist_item"])
    def test_an_embed_in_another_workspace_does_not_keep_it(self, where, storage, workspace, project, create_user):
        """An image is read only in its own workspace; an embed elsewhere never
        renders it. A table without a ``workspace`` column is scoped through
        its parent."""
        asset = unbound_image(workspace, project)
        other = Workspace.objects.create(name="Other", owner=create_user, slug=f"other-{uuid.uuid4().hex[:6]}")
        if where == "page":
            _page(other, create_user, description_html=embed(asset))
        else:
            ref_checklist_item(asset, other, None, create_user)

        assert sweep()["deleted"] == 1

    def test_a_failed_storage_delete_keeps_the_rows(self, storage, workspace, project):
        asset = unbound_image(workspace, project)
        storage.delete_files.return_value = False

        with pytest.raises(UnboundImageSweepError):
            sweep()

        assert exists(asset)
        assert cache.get(RUN_LOCK_KEY) is None, "a failed run releases the single-run guard"

    def test_a_shared_object_key_stays_in_storage(self, storage, workspace, project, create_user):
        asset = unbound_image(workspace, project)
        other = unbound_image(workspace, project, entity_type="ISSUE_ATTACHMENT", key=asset.asset.name)
        FileAsset.objects.filter(pk=other.pk).update(is_deleted=True, deleted_at=timezone.now())

        assert sweep()["deleted"] == 1
        storage.delete_files.assert_not_called()

    def test_a_run_is_capped_and_the_next_one_continues(self, storage, workspace, project, create_user):
        """Images that stay never block the ones behind them."""
        embedded = [unbound_image(workspace, project) for _ in range(3)]
        for asset in embedded:
            ref_work_item(asset, workspace, project, create_user)
        loose = [unbound_image(workspace, project) for _ in range(3)]

        runs = [sweep(batch_size=2, max_candidates=4) for _ in range(2)]

        assert runs[0]["candidates"] == 4
        assert sum(run["deleted"] for run in runs) == 3
        assert all(exists(asset) for asset in embedded)
        assert not any(exists(asset) for asset in loose)

    def test_one_run_at_a_time(self, storage, workspace, project):
        asset = unbound_image(workspace, project)
        cache.add(RUN_LOCK_KEY, "1", 60)

        assert sweep() == {"mode": "on", "skipped": True}
        assert exists(asset)

    def test_a_bind_between_the_search_and_the_lock_keeps_the_image(self, storage, workspace, project):
        asset = unbound_image(workspace, project)
        item = _work_item(workspace, project)
        search = unbound_assets.referenced_ids

        def search_then_bind(candidates):
            found = search(candidates)
            FileAsset.objects.filter(pk=asset.pk).update(issue=item)
            return found

        with patch("plane.utils.unbound_assets.referenced_ids", side_effect=search_then_bind):
            assert sweep()["deleted"] == 0

        assert exists(asset)
        storage.delete_files.assert_not_called()

    def test_references_are_searched_again_under_the_lock(self, storage, workspace, project):
        """A description committed after the first search is seen by the
        re-check made, under the row lock, immediately before the delete."""
        asset = unbound_image(workspace, project)
        search = unbound_assets.referenced_ids
        calls = []

        def search_then_embed(candidates):
            found = search(candidates)
            if not calls:
                Issue.all_objects.bulk_create(
                    [Issue(name="Late", workspace=workspace, project=project, description_html=embed(asset))]
                )
            calls.append(set(candidates))
            return found

        with patch("plane.utils.unbound_assets.referenced_ids", side_effect=search_then_embed):
            assert sweep()["deleted"] == 0

        assert len(calls) == 2 and calls[1] == {asset.id}
        assert exists(asset)

    def test_every_statement_is_bounded(self, storage, workspace, project):
        unbound_image(workspace, project)

        with CaptureQueriesContext(connection) as queries:
            sweep()

        sql = [query["sql"] for query in queries.captured_queries]
        assert any("SET LOCAL statement_timeout" in s for s in sql)
        assert any("SET LOCAL lock_timeout" in s for s in sql)
        assert any(s.rstrip().endswith("FOR UPDATE SKIP LOCKED") for s in sql)

    def test_a_batch_that_times_out_is_passed_over(self, storage, workspace, project, caplog):
        """A statement timeout rolls the batch back, is logged at ERROR with the
        batch's ids, and moves the cursor past it: the next run goes on."""
        images = sorted((unbound_image(workspace, project) for _ in range(4)), key=lambda asset: asset.id)
        search = unbound_assets.referenced_ids
        calls = []

        def time_out_once(candidates):
            calls.append(set(candidates))
            if len(calls) == 1:
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '1ms'")
                    cursor.execute("SELECT pg_sleep(1)")
            return search(candidates)

        with (
            patch("plane.utils.unbound_assets.referenced_ids", side_effect=time_out_once),
            caplog.at_level(logging.INFO, logger="plane.utils.unbound_assets"),
        ):
            first = sweep(batch_size=2, max_candidates=2)

        assert first["deleted"] == 0
        failed = next(r for r in caplog.records if "unbound-sweep-batch-failed" in r.getMessage())
        assert failed.levelno == logging.ERROR
        assert "rows rolled back, stored objects may already be deleted" in failed.getMessage()
        assert all(str(asset.id) in failed.getMessage() for asset in images[:2])
        assert cache.get(CURSOR_KEY) == str(images[1].id)

        assert sweep(batch_size=2, max_candidates=2)["deleted"] == 2
        assert [exists(asset) for asset in images] == [True, True, False, False]

    def test_dry_run_logs_every_candidate_and_deletes_nothing(self, storage, workspace, project, caplog):
        asset = unbound_image(workspace, project)

        with caplog.at_level(logging.INFO, logger="plane.utils.unbound_assets"):
            result = sweep(mode="dry-run")

        assert result == {"mode": "dry-run", "candidates": 1, "unreferenced": 1, "deleted": 0}
        assert exists(asset)
        storage.delete_files.assert_not_called()
        line = next(r.getMessage() for r in caplog.records if "unbound-sweep-candidate" in r.getMessage())
        assert str(asset.id) in line and asset.asset.name in line and str(workspace.id) in line
        assert f"age {OLD.days} days" in line

    def test_on_logs_every_deleted_image(self, storage, workspace, project, caplog):
        asset = unbound_image(workspace, project)

        with caplog.at_level(logging.INFO, logger="plane.utils.unbound_assets"):
            sweep(mode="on")

        line = next(r.getMessage() for r in caplog.records if "unbound-swept" in r.getMessage())
        assert str(asset.id) in line and asset.asset.name in line

    def test_off_does_nothing(self, storage, workspace, project):
        asset = unbound_image(workspace, project)

        with CaptureQueriesContext(connection) as queries:
            assert sweep(mode="off") == {"mode": "off", "candidates": 0, "unreferenced": 0, "deleted": 0}

        assert not queries.captured_queries
        assert exists(asset)

    def test_the_task_follows_the_setting(self, storage, workspace, project, settings):
        asset = unbound_image(workspace, project)
        settings.UNBOUND_IMAGE_SWEEP = "dry-run"
        assert delete_unbound_images()["deleted"] == 0
        assert exists(asset)

        settings.UNBOUND_IMAGE_SWEEP = "on"
        assert delete_unbound_images()["deleted"] == 1


@pytest.mark.unit
@pytest.mark.django_db
class TestWritersHoldEmbeddedImages:
    @pytest.mark.parametrize("model", ["issue", "page", "draft", "sticky"])
    def test_a_save_embedding_an_unbound_image_holds_it(self, model, workspace, project, create_user):
        asset = unbound_image(workspace, project, age=timedelta(0))
        html = embed(asset)

        with CaptureQueriesContext(connection) as queries:
            if model == "issue":
                _work_item(workspace, project, description_html=html)
            elif model == "page":
                _page(workspace, create_user, description_html=html)
            elif model == "draft":
                DraftIssue.objects.create(name="D", workspace=workspace, project=project, description_html=html)
            else:
                Sticky.objects.create(workspace=workspace, owner=create_user, description_html=html)

        held = [q["sql"] for q in queries.captured_queries if q["sql"].rstrip().endswith("FOR KEY SHARE")]
        assert len(held) == 1 and str(asset.id) in held[0]

    def test_a_save_that_does_not_write_the_description_holds_nothing(self, workspace, project):
        asset = unbound_image(workspace, project, age=timedelta(0))
        item = _work_item(workspace, project, description_html=embed(asset))
        item.name = "Renamed"

        with CaptureQueriesContext(connection) as queries:
            item.save(update_fields=["name"])

        assert not any("FOR KEY SHARE" in q["sql"] for q in queries.captured_queries)

    @pytest.mark.parametrize("model", ["issue", "page", "project"])
    def test_a_save_that_leaves_the_description_as_loaded_reads_none_of_it(
        self, model, workspace, project, create_user
    ):
        asset = unbound_image(workspace, project, age=timedelta(0))
        if model == "issue":
            row = Issue.objects.get(pk=_work_item(workspace, project, description_html=embed(asset)).pk)
        elif model == "page":
            row = Page.objects.get(pk=_page(workspace, create_user, description_html=embed(asset)).pk)
        else:
            Project.objects.filter(pk=project.pk).update(description_html=embed(asset))
            row = Project.objects.get(pk=project.pk)
        row.name = "Renamed"

        with CaptureQueriesContext(connection) as queries:
            row.save()

        assert not any("file_assets" in q["sql"] for q in queries.captured_queries)

    def test_a_changed_save_of_a_loaded_row_holds_what_it_embeds(self, workspace, project):
        kept = unbound_image(workspace, project, age=timedelta(0))
        added = unbound_image(workspace, project, age=timedelta(0))
        item = Issue.objects.get(pk=_work_item(workspace, project, description_html=embed(kept)).pk)
        item.description_html = embed(kept) + embed(added)

        with CaptureQueriesContext(connection) as queries:
            item.save()

        held = [q["sql"] for q in queries.captured_queries if q["sql"].rstrip().endswith("FOR KEY SHARE")]
        assert len(held) == 1 and str(added.id) in held[0]

    def test_a_save_reads_only_the_start_of_a_long_value(self):
        token = str(uuid.uuid4())
        padded = " " * MAX_SCANNED_CHARS + token

        assert uuid_tokens(token) == {token}
        for value in (padded, padded.encode(), memoryview(padded.encode()), {"text": padded}):
            assert uuid_tokens(value) == set()

    @pytest.mark.parametrize("writer", ["work item copy", "description copy", "module copy", "checklist items"])
    def test_bulk_and_queryset_writers_hold_what_they_write(self, writer, workspace, project, create_user):
        """Writers that bypass ``save`` hold the unbound images they embed in
        the transaction of the write, with one query for the whole batch."""
        asset = unbound_image(workspace, project, age=timedelta(0))
        other = unbound_image(workspace, project, age=timedelta(0))
        target = Project.objects.create(name="Copy", identifier="COPYH", workspace=workspace)
        if writer == "work item copy":
            sources = [_work_item(workspace, project, description_html=embed(image)) for image in (asset, other)]
            run = lambda: work_item_copy.copy_issue_batch(  # noqa: E731
                sources=sources,
                target_project=target,
                remap=work_item_copy.StoredRemap({}),
                type_ids=work_item_copy._available_type_ids(target),
            )
        elif writer == "description copy":
            url = f"/api/assets/v2/workspaces/{workspace.slug}/projects/{project.id}/{asset.id}/"
            html = f'<image-component src="{uuid.uuid4()}"></image-component><p><img src="{url}"></p>' + embed(
                other
            ).replace("image-component", "image-held")
            source = _work_item(workspace, project, description_html=html)
            copy = Issue.all_objects.bulk_create([Issue(name="Copy", workspace=workspace, project=target)])[0]
            Issue.all_objects.filter(pk=copy.pk).update(description_html=html)

            def run():
                with (
                    patch("plane.ext.services.issue_description_copy.S3Storage"),
                    patch("plane.ext.services.issue_description_copy.sync_with_external_service", return_value={}),
                ):
                    issue_description_copy.copy_descriptions(
                        job=SimpleNamespace(initiated_by_id=create_user.id),
                        target_project=target,
                        ids={source.id: copy.id},
                        tally=MagicMock(),
                    )
        elif writer == "module copy":
            for name, image in (("M1", asset), ("M2", other)):
                Module.objects.create(name=name, project=project, workspace=workspace, description_html=embed(image))
            context = SimpleNamespace(
                source=project, target=target, actor=create_user, remap=project_copy._Remap(), record=lambda *a: None
            )
            run = lambda: project_copy._copy_modules(context)  # noqa: E731
        else:
            template = WorkshopChecklistTemplate.objects.create(workspace=workspace, name="Held")
            items = [
                {"position": position, "title": "Prepare", "description": embed(image)}
                for position, image in ((1, asset), (2, other))
            ]
            run = lambda: _write_items(template, items, create_user)  # noqa: E731

        with CaptureQueriesContext(connection) as queries:
            run()

        held = [q["sql"] for q in queries.captured_queries if q["sql"].rstrip().endswith("FOR KEY SHARE")]
        assert len(held) == 1
        assert str(asset.id) in held[0] and str(other.id) in held[0]

    def test_a_revert_to_the_first_loaded_value_holds(self, workspace, project):
        """The loaded value is refreshed by each save: reverting to the value
        first loaded is a change from what the row now stores."""
        first = unbound_image(workspace, project, age=timedelta(0))
        second = unbound_image(workspace, project, age=timedelta(0))
        item = Issue.objects.get(pk=_work_item(workspace, project, description_html=embed(first)).pk)
        item.description_html = embed(second)
        item.save()
        item.description_html = embed(first)

        with CaptureQueriesContext(connection) as queries:
            item.save()

        held = [q["sql"] for q in queries.captured_queries if q["sql"].rstrip().endswith("FOR KEY SHARE")]
        assert len(held) == 1 and str(first.id) in held[0]

    def test_a_value_refreshed_from_the_database_is_the_loaded_one(self, workspace, project):
        first = unbound_image(workspace, project, age=timedelta(0))
        second = unbound_image(workspace, project, age=timedelta(0))
        item = Issue.objects.get(pk=_work_item(workspace, project, description_html=embed(first)).pk)
        Issue.objects.filter(pk=item.pk).update(description_html=embed(second))
        item.refresh_from_db()
        item.description_html = embed(first)

        with CaptureQueriesContext(connection) as queries:
            item.save()

        held = [q["sql"] for q in queries.captured_queries if q["sql"].rstrip().endswith("FOR KEY SHARE")]
        assert len(held) == 1 and str(first.id) in held[0]


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_an_image_a_save_is_holding_is_skipped(workspace, create_user):
    """A description save in progress holds the image ``FOR KEY SHARE``; the
    sweep's ``FOR UPDATE SKIP LOCKED`` passes over it instead of deleting it."""
    project = Project.objects.create(name="Held", identifier="HELD", workspace=workspace)
    asset = unbound_image(workspace, project)
    held, release = threading.Event(), threading.Event()

    def writer():
        try:
            from django.db import transaction

            with transaction.atomic():
                Issue.objects.create(name="Saving", workspace=workspace, project=project, description_html=embed(asset))
                held.set()
                release.wait(10)
                raise RuntimeError("roll back")
        except RuntimeError:
            pass
        finally:
            connections.close_all()

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        assert held.wait(10)
        with patch("plane.utils.unbound_assets.S3Storage") as storage_class:
            storage_class.return_value.delete_files.return_value = True
            result = sweep()
        assert result["unreferenced"] == 1 and result["deleted"] == 0
        assert exists(asset)
    finally:
        release.set()
        thread.join(10)
        cache.delete_many([RUN_LOCK_KEY, CURSOR_KEY])


# Every column whose name looks like it may hold rich text, classified. A new
# one fails ``test_every_description_like_column_is_classified`` until it is
# searched or listed here with the reason it cannot embed an image.
DESCRIPTION_LIKE = re.compile(r"description|comment|html|body|content|note|message|text")
NOT_REFERENCES = {
    # Plain text, shown as text, never as rich text with images.
    "db.AnalyticView.description",
    "db.Cycle.description",
    "db.Intake.description",
    "db.State.description",
    "db.Label.description",
    "db.IssueView.description",
    "db.Project.description",
    "db.Module.description",
    "db.Team.description",
    "db.IssueType.description",
    "db.APIToken.description",
    "db.Estimate.description",
    "db.EstimatePoint.description",
    "license.ChangeLog.description",
    "ext.IssueProperty.description",
    "ext.IssuePropertyValue.value_text",
    "ext.IssueWorkLog.description",
    # Metadata, not content.
    "db.Integration.description",
    # Derived plain text: the tags, and so every image, are stripped.
    "db.Issue.description_stripped",
    "db.DraftIssue.description_stripped",
    "db.IssueComment.comment_stripped",
    "db.IssueDescriptionVersion.description_stripped",
    "db.Page.description_stripped",
    "db.PageVersion.description_stripped",
    "db.Description.description_stripped",
    "db.DescriptionVersion.description_stripped",
    "db.Sticky.description_stripped",
    "db.Notification.message_stripped",
    # Logs, invitations, notices and notifications: nothing restores a
    # description from them.
    "db.IssueActivity.comment",
    "db.Notification.message",
    "db.Notification.message_html",
    "db.WebhookLog.request_body",
    "db.WebhookLog.response_body",
    "db.APIActivityLog.body",
    "db.APIActivityLog.response_body",
    "db.EmailOutbox.encrypted_message",
    "db.ProjectMemberInvite.message",
    "db.ProjectMember.comment",
    "db.WorkspaceMemberInvite.message",
    "ext.InstanceMaintenanceNotice.message",
    "ext.UserOpenPGPPolicy.note",
    "ext.OpenPGPAdminAction.note",
    "ext.FederatedLinkAuthorization.note",
    "ext.FederatedLinkAudit.note",
}
MUST_SEARCH = {
    "db.Issue.description_html",
    "db.Issue.description_json",
    "db.Issue.description_binary",
    "db.IssueDescriptionVersion.description_html",
    "db.IssueDescriptionVersion.description_binary",
    "db.DraftIssue.description_html",
    "db.DraftIssue.description_binary",
    "db.IssueComment.comment_html",
    "db.IssueComment.comment_json",
    "db.Description.description_html",
    "db.Description.description_binary",
    "db.DescriptionVersion.description_html",
    "db.DescriptionVersion.description_binary",
    "db.Page.description_html",
    "db.Page.description_json",
    "db.Page.description_binary",
    "db.PageVersion.description_html",
    "db.PageVersion.description_binary",
    "db.Sticky.description_html",
    "db.Sticky.description",
    "ext.WorkshopChecklistItem.description",
}


def _searched():
    return {f"{model._meta.label}.{field.name}" for model, field, _ in reference_columns()}


@pytest.mark.unit
def test_every_description_like_column_is_classified():
    searched = _searched()
    unclassified = []
    for model in apps.get_models():
        if not model.__module__.startswith("plane.") or model._meta.proxy or not model._meta.managed:
            continue
        for field in model._meta.concrete_fields:
            if not isinstance(field, (models.TextField, models.JSONField, models.BinaryField)):
                continue
            label = f"{model._meta.label}.{field.name}"
            if DESCRIPTION_LIKE.search(field.name) and label not in searched and label not in NOT_REFERENCES:
                unclassified.append(label)
    assert not unclassified, f"search these columns or list them in NOT_REFERENCES: {sorted(unclassified)}"
    assert not NOT_REFERENCES & searched


@pytest.mark.unit
def test_the_search_covers_every_description_table():
    assert MUST_SEARCH <= _searched()


@pytest.mark.unit
def test_a_table_without_a_workspace_is_scoped_through_its_parent():
    paths = {
        f"{model._meta.label}.{field.name}": path for model, field, path in reference_columns() if path is not None
    }
    assert paths["ext.WorkshopChecklistItem.description"].name == "template"
    assert all(path is not False for path in paths.values()), "every searched table reaches a workspace"


# Written only from their record's saved description, which held its images
# when it was saved; a version adds no id of its own.
HISTORY_MODELS = {"db.PageVersion", "db.IssueDescriptionVersion", "db.DescriptionVersion"}


@pytest.mark.unit
def test_every_model_with_a_searched_column_holds_on_save():
    unheld = {
        model._meta.label for model, _, _ in reference_columns() if not issubclass(model, HoldsEmbeddedUnboundImages)
    }
    assert unheld == HISTORY_MODELS


@pytest.mark.unit
def test_only_a_non_null_foreign_key_scopes_a_table_to_a_workspace():
    """A nullable key would drop its rows from the join, and their
    references with them; such a table counts in every workspace."""
    required = models.ForeignKey(Project, on_delete=models.CASCADE)
    optional = models.ForeignKey(Project, on_delete=models.CASCADE, null=True)

    assert _workspace_path(SimpleNamespace(_meta=SimpleNamespace(concrete_fields=[required]))) is required
    assert _workspace_path(SimpleNamespace(_meta=SimpleNamespace(concrete_fields=[optional]))) is False
    assert _workspace_path(SimpleNamespace(_meta=SimpleNamespace(concrete_fields=[optional, required]))) is required


@pytest.mark.unit
def test_the_sweep_is_scheduled():
    from plane.celery import app

    tasks = {entry["task"] for entry in app.conf.beat_schedule.values()}
    assert "plane.bgtasks.file_asset_task.delete_unbound_images" in tasks
