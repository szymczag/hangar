# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import ast
import inspect
from contextlib import nullcontext
import uuid
from pathlib import Path

import pytest
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from plane.db.models import Project, ProjectMember, Issue, FileAsset, Page, User
from unittest.mock import patch, MagicMock
from plane.bgtasks.copy_s3_object import (
    COPY_STORAGE_RETRIES,
    drop_images,
    extract_asset_ids,
    copy_s3_objects_of_description_and_assets,
    copy_assets,
    replace_asset_ids,
)
from plane.ext.services.issue_description_copy import _drop_images
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION
import base64


TASK_ID = "copy-task-1"


@pytest.mark.unit
class TestCopyS3Objects:
    """Test the copy_s3_objects_of_description_and_assets function"""

    @pytest.fixture
    def project(self, create_user, workspace):
        project = Project.objects.create(name="Test Project", identifier="test-project", workspace=workspace)

        # A project admin: the default role is GUEST, and the copy honours guest visibility.
        ProjectMember.objects.create(project=project, member=create_user, role=20)
        return project

    @pytest.fixture
    def issue(self, workspace, project, create_user):
        return Issue.objects.create(
            name="Test Issue",
            workspace=workspace,
            project_id=project.id,
            created_by=create_user,
            description_html='<div><image-component src="35e8b958-6ee5-43ce-ae56-fb0e776f421e"></image-component><image-component src="97988198-274f-4dfe-aa7a-4c0ffc684214"></image-component></div>',  # noqa: E501
        )

    @pytest.fixture
    def file_asset(self, workspace, project, issue, create_user):
        return FileAsset.objects.create(
            issue=issue,
            workspace=workspace,
            project=project,
            asset="workspace1/test-asset-1.jpg",
            attributes={
                "name": "test-asset-1.jpg",
                "size": 100,
                "type": "image/jpeg",
            },
            size=100,
            id="35e8b958-6ee5-43ce-ae56-fb0e776f421e",
            entity_type="ISSUE_DESCRIPTION",
            created_by=create_user,
            is_uploaded=True,
            upload_validation_version=UPLOAD_VALIDATION_VERSION,
        )

    def configure_storage(self, storage):
        def metadata(object_name):
            if str(object_name).endswith(".jpg"):
                content_type = "image/jpeg"
            else:
                content_type = "image/png"
            return {
                "ContentType": content_type,
                "ContentLength": 100,
                "ETag": '"asset-etag"',
            }

        storage.get_object_metadata.side_effect = metadata
        storage.copy_object.return_value = {"CopyObjectResult": {}}

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_copy_s3_objects_of_description_and_assets(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        FileAsset.objects.create(
            issue=issue,
            workspace=workspace,
            project=project,
            asset="workspace1/test-asset-2.png",
            attributes={
                "name": "test-asset-2.png",
                "size": 100,
                "type": "image/png",
            },
            size=100,
            id="97988198-274f-4dfe-aa7a-4c0ffc684214",
            entity_type="ISSUE_DESCRIPTION",
            created_by=create_user,
            is_uploaded=True,
            upload_validation_version=UPLOAD_VALIDATION_VERSION,
        )

        issue.save()

        # Set up mock S3 storage
        mock_storage_instance = MagicMock()
        mock_s3_storage.return_value = mock_storage_instance
        self.configure_storage(mock_storage_instance)

        # Mock the external service call to avoid actual HTTP requests
        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service") as mock_sync:
            mock_sync.return_value = {
                "description": "test description",
                "description_binary": base64.b64encode(b"test binary").decode(),
                "description_json": {"type": "doc", "content": []},
            }

            # Call the actual function (not .delay())
            copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=2
            )

        # Assert that copy_object was called for each asset
        assert mock_storage_instance.copy_object.call_count == 2

        # Get the updated issue and its new assets
        updated_issue = Issue.objects.get(id=issue.id)
        new_assets = FileAsset.objects.filter(
            issue=updated_issue,
            entity_type="ISSUE_DESCRIPTION",
        )

        # Verify new assets were created
        assert new_assets.count() == 4  # 2 original + 2 copied

    def _second_asset(self, workspace, project, issue, create_user):
        return FileAsset.objects.create(
            issue=issue,
            workspace=workspace,
            project=project,
            asset="workspace1/test-asset-2.png",
            attributes={"name": "test-asset-2.png", "size": 100, "type": "image/png"},
            size=100,
            id="97988198-274f-4dfe-aa7a-4c0ffc684214",
            entity_type="ISSUE_DESCRIPTION",
            created_by=create_user,
            is_uploaded=True,
            upload_validation_version=UPLOAD_VALIDATION_VERSION,
        )

    @pytest.mark.django_db
    @pytest.mark.parametrize("max_copies", [0, 1])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_the_copy_stops_at_the_charged_count_and_drops_the_rest(
        self, mock_s3_storage, max_copies, create_user, workspace, project, issue, file_asset
    ):
        """The request paid for `max_copies` files; the description may have
        gained images since, and none of them is stored or left pointing at
        the source's asset."""
        self._second_asset(workspace, project, issue, create_user)
        storage = MagicMock()
        mock_s3_storage.return_value = storage
        self.configure_storage(storage)
        originals = {"35e8b958-6ee5-43ce-ae56-fb0e776f421e", "97988198-274f-4dfe-aa7a-4c0ffc684214"}

        with (
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
            patch("plane.bgtasks.copy_s3_object.log") as log,
        ):
            copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=max_copies
            )

        assert storage.copy_object.call_count == max_copies
        html = Issue.objects.get(id=issue.id).description_html
        assert html.count("image-component src=") == max_copies
        assert not originals & set(extract_asset_ids(html, "image-component"))
        assert FileAsset.objects.filter(issue=issue).count() == 2 + max_copies
        log.warning.assert_called_once()
        assert log.warning.call_args.args[:2] == ("%s:assets-truncated %s copied %d, left %d uncopied", "issue")

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_bound_covering_every_image_copies_everything_and_notes_nothing(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        self._second_asset(workspace, project, issue, create_user)
        storage = MagicMock()
        mock_s3_storage.return_value = storage
        self.configure_storage(storage)
        with (
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
            patch("plane.bgtasks.copy_s3_object.log") as log,
        ):
            copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=2
            )
        assert storage.copy_object.call_count == 2
        log.warning.assert_not_called()

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_task_queued_without_a_bound_copies_everything_with_a_deprecation_warning(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """Compatibility for tasks queued by the previous release; removed in the next."""
        self._second_asset(workspace, project, issue, create_user)
        storage = MagicMock()
        mock_s3_storage.return_value = storage
        self.configure_storage(storage)
        with (
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
            patch("plane.bgtasks.copy_s3_object.log") as log,
        ):
            copy_s3_objects_of_description_and_assets("ISSUE", issue.id, project.id, "test-workspace", create_user.id)
        assert storage.copy_object.call_count == 2
        log.warning.assert_called_once()
        assert "copy-unbounded-deprecated" in log.warning.call_args.args[0]

    @pytest.mark.django_db
    @pytest.mark.parametrize("bound", [None, -1, "2", 1.5, True])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_invalid_bound_fails_closed(
        self, mock_s3_storage, bound, create_user, workspace, project, issue, file_asset
    ):
        """Only a missing bound (an old task) copies everything; a bad one copies nothing."""
        self._second_asset(workspace, project, issue, create_user)
        storage = MagicMock()
        mock_s3_storage.return_value = storage
        self.configure_storage(storage)
        with (
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
            patch("plane.bgtasks.copy_s3_object.log") as log,
        ):
            copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=bound
            )
        storage.copy_object.assert_not_called()
        assert FileAsset.objects.filter(issue=issue).count() == 2
        assert "image-component src=" not in Issue.objects.get(id=issue.id).description_html
        log.error.assert_called_once()

    def test_the_bound_is_keyword_only(self):
        for function in (copy_assets, copy_s3_objects_of_description_and_assets.run):
            parameter = inspect.signature(function).parameters["max_copies"]
            assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert inspect.signature(copy_assets).parameters["max_copies"].default is inspect.Parameter.empty
        with pytest.raises(TypeError):
            copy_s3_objects_of_description_and_assets.run("ISSUE", uuid.uuid4(), uuid.uuid4(), "slug", uuid.uuid4(), 3)

    @pytest.mark.django_db
    @pytest.mark.parametrize("spell", [str.upper, lambda value: value.replace("-", "")])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_image_spelled_otherwise_is_copied_and_rewritten(
        self, mock_s3_storage, spell, create_user, workspace, project, issue, file_asset
    ):
        """Mixed case and dashless srcs name the same asset: copied once and re-pointed."""
        second = self._second_asset(workspace, project, issue, create_user)
        Issue.objects.filter(id=issue.id).update(
            description_html=(
                f'<image-component src="{spell(str(file_asset.id))}"></image-component>'
                f'<image-component src="{spell(str(second.id))}"></image-component>'
            )
        )
        storage = MagicMock()
        mock_s3_storage.return_value = storage
        self.configure_storage(storage)
        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}):
            copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=2
            )
        assert storage.copy_object.call_count == 2
        html = Issue.objects.get(id=issue.id).description_html
        copies = set(extract_asset_ids(html, "image-component"))
        assert len(copies) == 2
        assert not copies & {str(file_asset.id), str(second.id)}
        assert set(map(str, FileAsset.objects.filter(issue=issue).values_list("id", flat=True))) >= copies

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_image_spelled_otherwise_beyond_the_bound_is_dropped(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        Issue.objects.filter(id=issue.id).update(
            description_html=f'<p>x</p><image-component src="{str(file_asset.id).upper()}"></image-component>'
        )
        storage = MagicMock()
        mock_s3_storage.return_value = storage
        self.configure_storage(storage)
        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}):
            copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=0
            )
        storage.copy_object.assert_not_called()
        assert "image-component" not in Issue.objects.get(id=issue.id).description_html

    def _run(self, issue, project, create_user, max_copies=2):
        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}):
            return copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=max_copies
            )

    @pytest.mark.django_db
    @pytest.mark.parametrize("reason", ["unreadable", "invalid"])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_image_the_caller_may_not_copy_is_dropped(
        self, mock_s3_storage, reason, create_user, workspace, project, issue, file_asset
    ):
        """Unreadable or invalid: removed, not left pointing at the source (FORK.md row 222)."""
        second = self._second_asset(workspace, project, issue, create_user)
        if reason == "invalid":
            FileAsset.objects.filter(pk=second.pk).update(
                attributes={"name": "x.exe", "type": "application/x-msdownload"}
            )
        self.configure_storage(mock_s3_storage.return_value)
        readable = (
            patch(
                "plane.bgtasks.copy_s3_object.can_read_file_asset",
                side_effect=lambda user_id, asset: str(asset.id) != str(second.id),
            )
            if reason == "unreadable"
            else nullcontext()
        )
        with readable:
            result = self._run(issue, project, create_user)

        html = Issue.objects.get(id=issue.id).description_html
        assert html.count("<image-component") == 1
        assert str(second.id) not in html and str(file_asset.id) not in html
        assert result == {"copied": 1, "dropped": 1, "truncated": 0, "kept": 0, "failed": 0, "retired": 0}

    @pytest.mark.django_db
    @pytest.mark.parametrize("reason", ["missing", "other_project", "other_entity_type", "legacy"])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_image_the_copy_does_not_match_keeps_its_source(
        self, mock_s3_storage, reason, create_user, workspace, project, issue, file_asset
    ):
        """Not copied and not removed: it rendered in the source and its reads are
        authorised per asset, so it renders in the copy for whoever may read it."""
        second = self._second_asset(workspace, project, issue, create_user)
        if reason == "missing":
            FileAsset.all_objects.filter(pk=second.pk).delete()
        elif reason == "other_project":
            elsewhere = Project.objects.create(name="Elsewhere", identifier="ELSE", workspace=workspace)
            FileAsset.objects.filter(pk=second.pk).update(project=elsewhere)
        elif reason == "other_entity_type":
            FileAsset.objects.filter(pk=second.pk).update(entity_type="PAGE_DESCRIPTION")
        else:
            FileAsset.objects.filter(pk=second.pk).update(upload_validation_version=0)
        self.configure_storage(mock_s3_storage.return_value)

        result = self._run(issue, project, create_user)

        html = Issue.objects.get(id=issue.id).description_html
        assert html.count("<image-component") == 2
        assert f'src="{second.id}"' in html
        assert str(file_asset.id) not in html
        assert mock_s3_storage.return_value.copy_object.call_count == 1
        assert result == {"copied": 1, "dropped": 0, "truncated": 0, "kept": 1, "failed": 0, "retired": 0}

    def _png_fails(self, storage, failures, mode):
        """The second image (the .png) hits a storage error ``failures`` times."""
        self.configure_storage(storage)
        metadata = storage.get_object_metadata.side_effect
        state = {"left": failures}

        def failing(source):
            return str(source).endswith(".png") and state["left"] > 0

        def copy_object(source, *args, **kwargs):
            if failing(source):
                state["left"] -= 1
                if mode == "raises":
                    raise RuntimeError("storage unavailable")
                return None
            return {"CopyObjectResult": {}}

        def head(name):
            if mode == "no_etag" and failing(name):
                state["left"] -= 1
                return None
            return metadata(name)

        storage.copy_object.side_effect = copy_object
        storage.get_object_metadata.side_effect = head

    @pytest.mark.django_db
    @pytest.mark.parametrize("mode", ["no_etag", "returns_none", "raises"])
    @patch("plane.bgtasks.copy_s3_object.log_exception")
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_storage_error_is_retried_without_copying_twice(
        self, mock_s3_storage, _log_exception, mode, create_user, workspace, project, issue, file_asset
    ):
        second = self._second_asset(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self._png_fails(storage, failures=1, mode=mode)

        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}):
            result = copy_s3_objects_of_description_and_assets.apply(
                args=["ISSUE", str(issue.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs={"max_copies": 2},
            ).get()

        sources = [call.args[0] for call in storage.copy_object.call_args_list]
        assert sources.count(file_asset.asset.name) == 1, "the retry reuses the copy already made"
        html = Issue.objects.get(id=issue.id).description_html
        assert str(second.id) not in html and str(file_asset.id) not in html
        assert html.count("<image-component") == 2
        assert FileAsset.objects.filter(issue=issue).count() == 4
        assert result["copied"] == 2 and result["failed"] == 0

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_storage_error_that_persists_keeps_the_source_after_bounded_retries(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        second = self._second_asset(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self._png_fails(storage, failures=100, mode="returns_none")

        with (
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
            patch("plane.bgtasks.copy_s3_object.log") as log,
        ):
            result = copy_s3_objects_of_description_and_assets.apply(
                args=["ISSUE", str(issue.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs={"max_copies": 2},
            ).get()

        sources = [call.args[0] for call in storage.copy_object.call_args_list]
        assert sources.count(second.asset.name) == 1 + COPY_STORAGE_RETRIES
        assert sources.count(file_asset.asset.name) == 1
        html = Issue.objects.get(id=issue.id).description_html
        assert f'src="{second.id}"' in html, "kept pointing at the source, as before the bound"
        assert FileAsset.objects.filter(issue=issue).count() == 3
        assert result == {"copied": 1, "dropped": 0, "truncated": 0, "kept": 1, "failed": 1, "retired": 0}
        assert any("assets-dropped" in call.args[0] for call in log.warning.call_args_list)

    def _apply(self, issue, project, create_user, *, max_copies, copied=None, task_id=TASK_ID):
        """Run the task as a worker would, under a task id (kept across retries)."""
        kwargs = {"max_copies": max_copies}
        if copied is not None:
            kwargs["copied"] = copied
        # The test's transaction never commits: run the on-commit callbacks
        # (the storage delete of retired copies) as a commit would.
        with (
            TestCase.captureOnCommitCallbacks(execute=True),
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
        ):
            return copy_s3_objects_of_description_and_assets.apply(
                args=["ISSUE", str(issue.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs=kwargs,
                task_id=task_id,
            ).get()

    def _earlier_copy(self, workspace, project, issue, create_user, **overrides):
        """A copy an earlier attempt of the task made, as ``copy_assets`` stores it."""
        fields = {
            "issue": issue,
            "workspace": workspace,
            "project": project,
            "asset": f"{workspace.id}/{uuid.uuid4().hex}-earlier.png",
            "attributes": {"name": "earlier.png", "size": 100, "type": "image/png"},
            "size": 100,
            "entity_type": "ISSUE_DESCRIPTION",
            "created_by": create_user,
            "is_uploaded": True,
            "upload_validation_version": UPLOAD_VALIDATION_VERSION,
            "storage_metadata": {"ValidationSource": "validated-description-copy", "CopyTaskId": TASK_ID},
        }
        fields.update(overrides)
        creator = fields.pop("created_by")
        asset = FileAsset(**fields)
        asset.save(created_by_id=creator.id)
        return asset

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_retry_reuses_an_earlier_copy_within_the_bound(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        second = self._second_asset(workspace, project, issue, create_user)
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        self.configure_storage(mock_s3_storage.return_value)
        copied = [{"old_asset_id": str(file_asset.id), "new_asset_id": str(earlier.id)}]
        result = self._apply(issue, project, create_user, max_copies=1, copied=copied)
        mock_s3_storage.return_value.copy_object.assert_not_called()
        html = Issue.objects.get(id=issue.id).description_html
        assert f'src="{earlier.id}"' in html
        assert str(second.id) not in html
        assert result["copied"] == 1 and result["truncated"] == 1 and result["retired"] == 0

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_earlier_copy_whose_source_left_still_counts_and_is_retired(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """Attempt 1 copied A; the description then lost A and gained B and C.
        With ``max_copies=2`` attempt 2 copies only one: A's copy counts too,
        and is retired with its stored object (FORK.md row 222)."""
        self._second_asset(workspace, project, issue, create_user)  # B and C: the fixture's two images
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        storage.delete_files.return_value = True
        copied = [{"old_asset_id": str(uuid.uuid4()), "new_asset_id": str(earlier.id)}]  # A, no longer embedded

        result = self._apply(issue, project, create_user, max_copies=2, copied=copied)

        assert storage.copy_object.call_count == 1
        html = Issue.objects.get(id=issue.id).description_html
        assert html.count("<image-component") == 1
        assert str(earlier.id) not in html
        retired = FileAsset.all_objects.get(pk=earlier.pk)
        assert retired.is_deleted and retired.deleted_at is not None
        storage.delete_files.assert_any_call([earlier.asset.name])
        assert result["copied"] == 1 and result["truncated"] == 1 and result["retired"] == 1

    @pytest.mark.django_db
    @pytest.mark.parametrize("forgery", ["no_row", "not_a_copy", "another_user", "another_record", "another_task"])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_copied_entry_that_is_not_this_tasks_copy_is_ignored(
        self, mock_s3_storage, forgery, create_user, workspace, project, issue, file_asset
    ):
        """``copied=`` cannot point the rewrite at another file or spend the bound."""
        second = self._second_asset(workspace, project, issue, create_user)
        if forgery == "no_row":
            new_id = uuid.uuid4()
        elif forgery == "not_a_copy":
            new_id = second.id
        elif forgery == "another_user":
            other = User.objects.create(email=f"o-{uuid.uuid4().hex[:8]}@hangar.test", username=uuid.uuid4().hex)
            new_id = self._earlier_copy(workspace, project, issue, create_user, created_by=other).id
        elif forgery == "another_record":
            elsewhere = Issue.objects.create(name="Other", workspace=workspace, project_id=project.id)
            new_id = self._earlier_copy(workspace, project, elsewhere, create_user).id
        else:
            new_id = self._earlier_copy(
                workspace,
                project,
                issue,
                create_user,
                storage_metadata={"ValidationSource": "validated-description-copy", "CopyTaskId": "another-task"},
            ).id
        self.configure_storage(mock_s3_storage.return_value)
        copied = [{"old_asset_id": str(file_asset.id), "new_asset_id": str(new_id)}]

        result = self._apply(issue, project, create_user, max_copies=2, copied=copied)

        assert mock_s3_storage.return_value.copy_object.call_count == 2
        html = Issue.objects.get(id=issue.id).description_html
        assert str(new_id) not in html
        assert result["copied"] == 2 and result["retired"] == 0

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_deleted_earlier_copy_still_counts_but_is_not_reused(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """The user may delete a copy; it was stored, so it still spends the bound."""
        self._second_asset(workspace, project, issue, create_user)
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        FileAsset.objects.filter(pk=earlier.pk).update(is_deleted=True, deleted_at=timezone.now())
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        copied = [{"old_asset_id": str(file_asset.id), "new_asset_id": str(earlier.id)}]

        result = self._apply(issue, project, create_user, max_copies=2, copied=copied)

        assert storage.copy_object.call_count == 1
        storage.delete_files.assert_not_called()
        html = Issue.objects.get(id=issue.id).description_html
        assert str(earlier.id) not in html
        assert html.count("<image-component") == 1
        assert result["copied"] == 1 and result["truncated"] == 1 and result["retired"] == 0

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_running_a_completed_message_again_destroys_nothing(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """Duplicate delivery or a re-queue of a message with ``copied=``: the
        description now embeds the copies themselves, which must stay."""
        self._second_asset(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        self._apply(issue, project, create_user, max_copies=2)
        copies = FileAsset.objects.filter(issue=issue, storage_metadata__CopyTaskId=TASK_ID)
        assert copies.count() == 2
        html = Issue.objects.get(id=issue.id).description_html
        sources = {"35e8b958-6ee5-43ce-ae56-fb0e776f421e", "97988198-274f-4dfe-aa7a-4c0ffc684214"}
        new_ids = set(extract_asset_ids(html, "image-component"))
        assert not new_ids & sources
        copied = [
            {"old_asset_id": old, "new_asset_id": new}
            for old, new in zip(sorted(sources), sorted(new_ids))  # pairing is irrelevant: no source is embedded
        ]
        storage.reset_mock()
        self.configure_storage(storage)

        result = self._apply(issue, project, create_user, max_copies=2, copied=copied)

        storage.delete_files.assert_not_called()
        storage.copy_object.assert_not_called()
        assert not FileAsset.all_objects.filter(pk__in=new_ids, is_deleted=True).exists()
        assert Issue.objects.get(id=issue.id).description_html == html
        assert result["retired"] == 0 and result["truncated"] == 0

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_message_carrying_another_tasks_copies_retires_nothing(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        earlier = self._earlier_copy(workspace, project, issue, create_user)  # made by TASK_ID
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        copied = [{"old_asset_id": str(uuid.uuid4()), "new_asset_id": str(earlier.id)}]

        result = self._apply(issue, project, create_user, max_copies=2, copied=copied, task_id="forged-task")

        storage.delete_files.assert_not_called()
        earlier = FileAsset.all_objects.get(pk=earlier.pk)
        assert earlier.is_deleted is False and earlier.deleted_at is None
        assert result["retired"] == 0

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_retired_copy_is_marked_and_a_failed_storage_delete_names_it(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        storage.delete_files.return_value = False
        copied = [{"old_asset_id": str(uuid.uuid4()), "new_asset_id": str(earlier.id)}]

        with patch("plane.bgtasks.copy_s3_object.log") as log:
            self._apply(issue, project, create_user, max_copies=2, copied=copied)

        retired = FileAsset.all_objects.get(pk=earlier.pk)
        assert retired.is_deleted and retired.storage_metadata.get("RetiredBy") == "description-copy"
        failure = next(c for c in log.warning.call_args_list if "retire-storage-failed" in c.args[0])
        assert str(earlier.id) in failure.args[1] and earlier.asset.name in failure.args[2]

    def _edit_during_copy(self, storage, issue, edit):
        """Apply ``edit`` to the stored description while the first file is copied,
        as a user editing the record while the task runs."""
        copy_object = storage.copy_object.side_effect
        state = {"done": False}

        def copying(*args, **kwargs):
            if not state["done"]:
                state["done"] = True
                current = Issue.objects.get(id=issue.id).description_html
                Issue.objects.filter(id=issue.id).update(description_html=edit(current))
            return copy_object(*args, **kwargs) if copy_object else {"CopyObjectResult": {}}

        storage.copy_object.side_effect = copying

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_copy_an_edit_embeds_while_the_task_runs_is_not_retired(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """The description is read again in the transaction that rewrites it
        (FORK.md row 239): an edit made meanwhile that embeds an earlier copy
        keeps that copy, and the edit itself is not overwritten."""
        self._second_asset(workspace, project, issue, create_user)
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        storage.delete_files.return_value = True
        self._edit_during_copy(
            storage,
            issue,
            lambda html: html + f'<p>edited</p><image-component src="{earlier.id}"></image-component>',
        )
        copied = [{"old_asset_id": str(uuid.uuid4()), "new_asset_id": str(earlier.id)}]

        result = self._apply(issue, project, create_user, max_copies=3, copied=copied)

        html = Issue.objects.get(id=issue.id).description_html
        assert "<p>edited</p>" in html
        assert f'src="{earlier.id}"' in html
        kept = FileAsset.all_objects.get(pk=earlier.pk)
        assert kept.is_deleted is False and kept.deleted_at is None
        assert "RetiredBy" not in (kept.storage_metadata or {})
        storage.delete_files.assert_not_called()
        assert result["copied"] == 2 and result["retired"] == 0
        assert html.count("<image-component") == 3

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_image_an_edit_removes_while_the_task_runs_has_its_copy_retired(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """A copy made for an image the current description no longer embeds is
        retired, not left bound to the record with nothing referencing it."""
        second = self._second_asset(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        storage.delete_files.return_value = True
        self._edit_during_copy(
            storage,
            issue,
            lambda html: html.replace(f'<image-component src="{second.id}"></image-component>', ""),
        )

        result = self._apply(issue, project, create_user, max_copies=2)

        html = Issue.objects.get(id=issue.id).description_html
        assert html.count("<image-component") == 1 and str(file_asset.id) not in html
        live = FileAsset.objects.filter(issue=issue, storage_metadata__CopyTaskId=TASK_ID)
        assert [str(asset.id) for asset in live] == extract_asset_ids(html, "image-component")
        retired = FileAsset.all_objects.get(issue=issue, storage_metadata__CopyTaskId=TASK_ID, is_deleted=True)
        assert retired.storage_metadata.get("RetiredBy") == "description-copy"
        storage.delete_files.assert_called_once_with([retired.asset.name])
        assert result["copied"] == 2 and result["retired"] == 1

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_the_storage_delete_runs_after_the_rows_are_committed(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """No object is deleted while the entity row is held: a rollback must not
        leave live rows whose objects are gone."""
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        seen = {}
        depth = len(connection.atomic_blocks)  # the test's own transaction

        def delete_files(keys):
            seen["in_atomic"] = len(connection.atomic_blocks) > depth
            return True

        storage.delete_files.side_effect = delete_files
        copied = [{"old_asset_id": str(uuid.uuid4()), "new_asset_id": str(earlier.id)}]

        self._apply(issue, project, create_user, max_copies=2, copied=copied)

        assert seen == {"in_atomic": False}

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_no_object_is_deleted_when_the_rewrite_rolls_back(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """The storage delete is registered with ``on_commit``: a transaction
        that rolls back deletes nothing."""
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        copied = [{"old_asset_id": str(uuid.uuid4()), "new_asset_id": str(earlier.id)}]

        with (
            TestCase.captureOnCommitCallbacks(execute=False) as callbacks,
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
        ):
            copy_s3_objects_of_description_and_assets.apply(
                args=["ISSUE", str(issue.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs={"max_copies": 2, "copied": copied},
                task_id=TASK_ID,
            ).get()

        storage.delete_files.assert_not_called()
        assert len(callbacks) == 1

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_a_retired_copys_object_stays_while_a_deleted_row_names_it(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        earlier = self._earlier_copy(workspace, project, issue, create_user)
        other = self._earlier_copy(workspace, project, issue, create_user, asset=earlier.asset.name)
        FileAsset.objects.filter(pk=other.pk).update(is_deleted=True, deleted_at=timezone.now())
        storage = mock_s3_storage.return_value
        self.configure_storage(storage)
        storage.delete_files.return_value = True
        copied = [{"old_asset_id": str(uuid.uuid4()), "new_asset_id": str(earlier.id)}]

        result = self._apply(issue, project, create_user, max_copies=2, copied=copied)

        assert result["retired"] == 1
        storage.delete_files.assert_not_called()

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_the_rewrite_and_the_conversion_lock_the_row(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        self.configure_storage(mock_s3_storage.return_value)
        external = {"description_binary": base64.b64encode(b"doc").decode(), "description_json": {"type": "doc"}}

        with (
            CaptureQueriesContext(connection) as queries,
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value=external),
        ):
            copy_s3_objects_of_description_and_assets.apply(
                args=["ISSUE", str(issue.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs={"max_copies": 2},
            ).get()

        locks = [
            query["sql"]
            for query in queries.captured_queries
            if query["sql"].rstrip().endswith("FOR NO KEY UPDATE") and '"issues"' in query["sql"]
        ]
        assert len(locks) == 2, "the rewrite and the conversion each lock the work item row"
        assert bytes(Issue.objects.get(id=issue.id).description_binary) == b"doc"

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_edit_during_the_conversion_keeps_its_binary(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """The live server converts the rewritten HTML; an edit saved meanwhile
        carries its own binary, which the stale conversion must not replace."""
        self.configure_storage(mock_s3_storage.return_value)

        def convert(entity_name, html):
            Issue.objects.filter(id=issue.id).update(
                description_html="<p>edited</p>", description_binary=b"edited-binary", description_json={"e": 1}
            )
            return {"description_binary": base64.b64encode(b"stale").decode(), "description_json": {"s": 1}}

        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service", side_effect=convert):
            copy_s3_objects_of_description_and_assets.apply(
                args=["ISSUE", str(issue.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs={"max_copies": 2},
            ).get()

        stored = Issue.objects.get(id=issue.id)
        assert stored.description_html == "<p>edited</p>"
        assert bytes(stored.description_binary) == b"edited-binary"
        assert stored.description_json == {"e": 1}

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_edit_reverted_during_the_conversion_keeps_its_binary(
        self, mock_s3_storage, create_user, workspace, project, issue, file_asset
    ):
        """An edit and its revert saved during the conversion leave the same
        HTML but newer state; the stale conversion must not replace it."""
        self.configure_storage(mock_s3_storage.return_value)

        def convert(entity_name, html):
            edited = Issue.objects.get(id=issue.id)
            edited.description_html = "<p>edited</p>"
            edited.save()
            edited.description_html = html
            edited.description_binary = b"reverted-binary"
            edited.description_json = {"r": 1}
            edited.save()
            return {"description_binary": base64.b64encode(b"stale").decode(), "description_json": {"s": 1}}

        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service", side_effect=convert):
            copy_s3_objects_of_description_and_assets.apply(
                args=["ISSUE", str(issue.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs={"max_copies": 2},
            ).get()

        stored = Issue.objects.get(id=issue.id)
        assert bytes(stored.description_binary) == b"reverted-binary"
        assert stored.description_json == {"r": 1}

    @pytest.mark.django_db
    @pytest.mark.parametrize("synced", [False, True])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_the_duplicated_page_keeps_its_creator(self, mock_s3_storage, synced, create_user, workspace, project):
        """The worker has no current user; its saves must not clear the
        ``created_by`` and ``updated_by`` the duplicate request set (FORK.md row 239)."""
        page = Page(name="Copy", workspace=workspace, owned_by=create_user, description_html="<p>text</p>")
        page.save(created_by_id=create_user.id)
        Page.objects.filter(pk=page.pk).update(updated_by=create_user)
        self.configure_storage(mock_s3_storage.return_value)
        external = (
            {"description_binary": base64.b64encode(b"doc").decode(), "description_json": {"type": "doc"}}
            if synced
            else {}
        )

        with patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value=external):
            copy_s3_objects_of_description_and_assets.apply(
                args=["PAGE", str(page.id), str(project.id), "test-workspace", str(create_user.id)],
                kwargs={"max_copies": 0},
            ).get()

        page = Page.objects.get(pk=page.pk)
        assert page.created_by_id == create_user.id
        assert page.updated_by_id == create_user.id
        if synced:
            assert bytes(page.description_binary) == b"doc"

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_copy_assets_successful(
        self,
        mock_s3_storage,
        workspace,
        project,
        issue,
        file_asset,
        create_user,
    ):
        """Test successful copying of assets"""
        # Arrange
        mock_storage_instance = MagicMock()
        mock_s3_storage.return_value = mock_storage_instance
        self.configure_storage(mock_storage_instance)

        # Act
        result = copy_assets(
            entity=issue,
            entity_identifier=issue.id,
            project_id=project.id,
            asset_ids=[file_asset.id],
            user_id=create_user.id,
            max_copies=1,
        )

        # Assert
        # Verify S3 copy was called
        mock_storage_instance.copy_object.assert_called_once()

        # Verify new asset was created
        assert len(result) == 1
        new_asset_id = result[0]["new_asset_id"]
        new_asset = FileAsset.objects.get(id=new_asset_id)

        # Verify asset properties were copied correctly
        assert new_asset.workspace == workspace
        assert new_asset.project_id == project.id
        assert new_asset.entity_type == file_asset.entity_type
        assert new_asset.attributes == file_asset.attributes
        assert new_asset.size == file_asset.size
        assert new_asset.is_uploaded is True
        assert new_asset.upload_validation_version == UPLOAD_VALIDATION_VERSION

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_copy_assets_empty_asset_ids(self, mock_s3_storage, workspace, project, issue):
        """Test copying with empty asset_ids list"""
        # Arrange
        mock_storage_instance = MagicMock()
        mock_s3_storage.return_value = mock_storage_instance

        # Act
        result = copy_assets(
            entity=issue,
            entity_identifier=issue.id,
            project_id=project.id,
            asset_ids=[],
            user_id=issue.created_by_id,
            max_copies=1,
        )

        # Assert
        assert result == []
        mock_storage_instance.copy_object.assert_not_called()

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_copy_assets_nonexistent_asset(self, mock_s3_storage, workspace, project, issue):
        """Test copying with non-existent asset ID"""
        # Arrange
        mock_storage_instance = MagicMock()
        mock_s3_storage.return_value = mock_storage_instance
        non_existent_id = "00000000-0000-0000-0000-000000000000"

        # Act
        result = copy_assets(
            entity=issue,
            entity_identifier=issue.id,
            project_id=project.id,
            asset_ids=[non_existent_id],
            user_id=issue.created_by_id,
            max_copies=1,
        )

        # Assert
        assert result == []
        mock_storage_instance.copy_object.assert_not_called()

    @pytest.mark.django_db
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_copy_assets_rejects_unvalidated_pending_source(
        self,
        mock_s3_storage,
        workspace,
        project,
        issue,
        file_asset,
    ):
        file_asset.is_uploaded = False
        file_asset.upload_validation_version = 0
        file_asset.asset.name = f"{workspace.id}/pending/untrusted.jpg"
        file_asset.save(
            update_fields=[
                "asset",
                "is_uploaded",
                "upload_validation_version",
            ]
        )

        result = copy_assets(
            entity=issue,
            entity_identifier=issue.id,
            project_id=project.id,
            asset_ids=[file_asset.id],
            user_id=issue.created_by_id,
            max_copies=1,
        )

        assert result == []
        mock_s3_storage.return_value.copy_object.assert_not_called()


@pytest.mark.unit
def test_extract_asset_ids_skips_external_urls():
    """External image srcs used to reach ``FileAsset.objects.filter(id__in=...)`` and
    raise "is not a valid UUID", aborting the whole asset copy on page duplicate."""
    asset_id = str(uuid.uuid4())
    html = (
        f'<image-component src="{asset_id}"></image-component>'
        '<image-component src="https://media.docs.plane.so/seed_assets/31.png"></image-component>'
        "<image-component></image-component>"
    )

    assert extract_asset_ids(html, "image-component") == [asset_id]


@pytest.mark.unit
def test_extract_asset_ids_keeps_uuids_of_any_version():
    """Only non-UUID srcs are skipped; an asset id need not be a version 4 UUID."""
    asset_ids = ["11111111-1111-1111-1111-111111111111", str(uuid.uuid1())]
    html = "".join(f'<image-component src="{asset_id}"></image-component>' for asset_id in asset_ids)

    assert extract_asset_ids(html, "image-component") == asset_ids


ASSET_ID = "35e8b958-6ee5-43ce-ae56-fb0e776f421e"
SPELLINGS = [ASSET_ID, ASSET_ID.upper(), ASSET_ID.replace("-", ""), ASSET_ID.upper().replace("-", "")]


@pytest.mark.unit
@pytest.mark.parametrize("src", SPELLINGS)
def test_extract_asset_ids_returns_the_canonical_spelling(src):
    html = f'<image-component src="{src}"></image-component>'
    assert extract_asset_ids(html, "image-component") == [ASSET_ID]


@pytest.mark.unit
@pytest.mark.parametrize("src", SPELLINGS)
def test_replace_asset_ids_matches_any_spelling(src):
    new_id = str(uuid.uuid4())
    external = '<image-component src="https://x.test/a.png"></image-component>'
    html = f'<image-component src="{src}"></image-component>{external}'
    updated = replace_asset_ids(html, "image-component", [{"old_asset_id": ASSET_ID, "new_asset_id": new_id}])
    assert f'src="{new_id}"' in updated
    assert src not in updated
    assert 'src="https://x.test/a.png"' in updated


@pytest.mark.unit
@pytest.mark.parametrize("src", SPELLINGS)
@pytest.mark.parametrize("helper", [drop_images, _drop_images])
def test_drop_images_matches_any_spelling(src, helper):
    html = f'<p>keep</p><image-component src="{src}"></image-component>'
    assert helper(html, {ASSET_ID}) == "<p>keep</p>"
    assert helper(html, {ASSET_ID.upper()}) == "<p>keep</p>"


TASK = "copy_s3_objects_of_description_and_assets"
MODULE = "plane.bgtasks.copy_s3_object"
MODULE_NAME = MODULE.rsplit(".", 1)[1]
TASK_PATH = f"{MODULE}.{TASK}"
CALL_METHODS = {"delay", "s", "si", "apply_async"}


def _keywords(kind, call):
    """The keyword names a recognised call passes to the task, or None if unknown."""
    if kind == "apply_async":
        kwargs = next((k.value for k in call.keywords if k.arg == "kwargs"), None)
        if not isinstance(kwargs, ast.Dict) or not all(isinstance(k, ast.Constant) for k in kwargs.keys):
            return None
        return {k.value for k in kwargs.keys}
    if any(k.arg is None for k in call.keywords):
        return None  # **kwargs: cannot be checked
    return {k.arg for k in call.keywords}


def bound_violations(source, filename="<source>"):
    """Every reference to the copy task or its module that is not a bounded call.

    Recognised: ``task(...)``, ``task.delay(...)``, ``task.s(...)``,
    ``task.si(...)`` with ``max_copies=`` and ``task.apply_async(kwargs={...})``
    with a ``"max_copies"`` key, through any import alias of the task or the
    module. ``copied=`` is refused: only the task's own retry passes it.
    Anything else that names the task is refused: a bare reference (passed
    around, stored), other methods such as ``.apply()`` or ``.signature()``,
    ``**kwargs``, and any string equal to its name or naming the module (as in
    ``send_task`` or ``import_module``). A module alias may only be used to
    read a member by name (``module.member``), never passed to ``getattr``.
    """
    tree = ast.parse(source, filename=filename)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    names, modules = {TASK}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == MODULE:
                names |= {alias.asname or alias.name for alias in node.names if alias.name == TASK}
            elif node.module == MODULE.rsplit(".", 1)[0]:
                modules |= {alias.asname or alias.name for alias in node.names if alias.name == MODULE_NAME}
        elif isinstance(node, ast.Import):
            modules |= {alias.asname for alias in node.names if alias.name == MODULE and alias.asname}
    violations = []
    for node in ast.walk(tree):
        where = f"{filename}:{getattr(node, 'lineno', 0)}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value == TASK or node.value == MODULE or node.value.startswith(f"{MODULE}."):
                violations.append(f"{where}: the task or its module named by string")
            continue
        is_module = (isinstance(node, ast.Name) and node.id in modules) or (
            isinstance(node, ast.Attribute) and node.attr == MODULE_NAME
        )
        if is_module:
            parent = parents.get(node)
            if not (isinstance(parent, ast.Attribute) and parent.value is node):
                violations.append(f"{where}: the module used other than to read a member by name")
            continue
        is_ref = (isinstance(node, ast.Name) and node.id in names) or (
            isinstance(node, ast.Attribute) and node.attr == TASK
        )
        if not is_ref:
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.Call) and parent.func is node:
            kind, call = "call", parent
        elif (
            isinstance(parent, ast.Attribute)
            and parent.attr in CALL_METHODS
            and isinstance(parents.get(parent), ast.Call)
            and parents[parent].func is parent
        ):
            kind, call = parent.attr, parents[parent]
        else:
            violations.append(f"{where}: the task referenced other than by a recognised call")
            continue
        keywords = _keywords(kind, call)
        if keywords is None or "max_copies" not in keywords:
            violations.append(f"{where}: max_copies not passed")
        elif "copied" in keywords:
            violations.append(f"{where}: copied= is passed only by the task's own retry")
    return violations


@pytest.mark.unit
@pytest.mark.parametrize(
    "source",
    [
        f"{TASK}.delay(1, max_copies=2)",
        f"{TASK}.s(1, max_copies=2)",
        f"{TASK}.si(1, max_copies=2)",
        f"{TASK}(1, max_copies=2)",
        f"{TASK}.apply_async(args=[1], kwargs={{'max_copies': 2}})",
        f"from plane.bgtasks.copy_s3_object import {TASK} as copy\ncopy.delay(1, max_copies=2)",
        f"import plane.bgtasks.copy_s3_object as m\nm.{TASK}.delay(1, max_copies=2)",
        f"from plane.bgtasks import copy_s3_object\ncopy_s3_object.{TASK}.delay(1, max_copies=2)",
        "from plane.bgtasks.copy_s3_object import extract_asset_ids\nextract_asset_ids('', 'img')",
        "from plane.bgtasks import copy_s3_object as m\nm.drop_images('', set())",
    ],
)
def test_the_scan_accepts_a_bounded_call(source):
    assert bound_violations(source) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "source",
    [
        f"{TASK}.delay(1)",
        f"{TASK}(1)",
        f"{TASK}.apply_async(args=[1])",
        f"{TASK}.apply_async(args=[1], kwargs=options)",
        f"{TASK}.apply(kwargs={{'max_copies': 2}})",
        f"{TASK}.signature(kwargs={{'max_copies': 2}})",
        f"task = {TASK}",
        f"run(task={TASK})",
        f"from plane.bgtasks.copy_s3_object import {TASK} as copy\ncopy.delay(1)",
        f"from plane.bgtasks.copy_s3_object import {TASK} as copy\nqueue(copy)",
        f"import plane.bgtasks.copy_s3_object as m\nm.{TASK}.apply()",
        f"app.send_task('{TASK_PATH}', kwargs={{'max_copies': 2}})",
        f"signature('{TASK}', kwargs={{'max_copies': 2}})",
        f"{TASK}.delay(1, max_copies=2, copied=[])",
        f"{TASK}.apply_async(args=[1], kwargs={{'max_copies': 2, 'copied': []}})",
        f"{TASK}.delay(1, **options)",
        "from plane.bgtasks import copy_s3_object as m\ngetattr(m, name).delay(1)",
        "from plane.bgtasks import copy_s3_object\nrun(copy_s3_object)",
        "import plane.bgtasks.copy_s3_object as m\nqueue(m)",
        "import plane.bgtasks.copy_s3_object\ngetattr(plane.bgtasks.copy_s3_object, name)",
        f"importlib.import_module('{MODULE}')",
    ],
)
def test_the_scan_refuses_anything_else(source):
    assert bound_violations(source)


@pytest.mark.unit
def test_every_caller_passes_max_copies():
    """No code may queue the copy without a bound (FORK.md row 222).

    TODO(next release): drop the task's compatibility path for tasks queued
    without ``max_copies`` and make ``copy_assets`` refuse ``None``.
    """
    root = Path(__file__).resolve().parents[3]
    callers, violations = [], []
    for path in root.rglob("*.py"):
        relative = path.relative_to(root)
        if "tests" in relative.parts:
            continue
        source = path.read_text(encoding="utf-8")
        if MODULE_NAME not in source:
            continue
        callers.append(str(relative))
        violations += bound_violations(source, str(relative))
    assert callers, "the scan found no caller; it is not looking where the callers are"
    assert violations == []


@pytest.mark.unit
@pytest.mark.parametrize("entity_name, variant", [("PAGE", "document"), ("ISSUE", "rich")])
def test_conversion_uses_the_editor_variant_of_the_entity(settings, entity_name, variant):
    """A page converts with the document editor, whose schema keeps work item embeds."""
    from plane.bgtasks.copy_s3_object import sync_with_external_service

    settings.LIVE_URL = "http://live.internal"
    settings.LIVE_SERVER_SECRET_KEY = "unit-test-live-secret"
    with patch("plane.bgtasks.copy_s3_object.requests.post") as post:
        post.return_value.status_code = 200
        post.return_value.json.return_value = {}
        sync_with_external_service(entity_name, "<p>body</p>")

    assert post.call_args.kwargs["json"]["variant"] == variant
