# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import ast
import inspect
from contextlib import nullcontext
import uuid
from pathlib import Path

import pytest
from plane.db.models import Project, ProjectMember, Issue, FileAsset
from unittest.mock import patch, MagicMock
from plane.bgtasks.copy_s3_object import (
    drop_images,
    extract_asset_ids,
    copy_s3_objects_of_description_and_assets,
    copy_assets,
    replace_asset_ids,
)
from plane.ext.services.issue_description_copy import _drop_images
from plane.utils.file_asset_upload import UPLOAD_VALIDATION_VERSION
import base64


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

    @pytest.mark.django_db
    @pytest.mark.parametrize("reason", ["missing", "other_project", "unreadable", "invalid", "copy_failed"])
    @patch("plane.bgtasks.copy_s3_object.S3Storage")
    def test_an_image_the_copy_cannot_make_is_dropped(
        self, mock_s3_storage, reason, create_user, workspace, project, issue, file_asset
    ):
        """Not left pointing at the source's file, as in the work item copy (FORK.md row 220)."""
        second = self._second_asset(workspace, project, issue, create_user)
        if reason == "missing":
            FileAsset.all_objects.filter(pk=second.pk).delete()
        elif reason == "other_project":
            elsewhere = Project.objects.create(name="Elsewhere", identifier="ELSE", workspace=workspace)
            FileAsset.objects.filter(pk=second.pk).update(project=elsewhere)
        elif reason == "invalid":
            FileAsset.objects.filter(pk=second.pk).update(
                attributes={"name": "x.exe", "type": "application/x-msdownload"}
            )
        storage = MagicMock()
        mock_s3_storage.return_value = storage
        self.configure_storage(storage)
        if reason == "copy_failed":
            storage.copy_object.side_effect = lambda source, *args, **kwargs: (
                None if source.endswith(".png") else {"CopyObjectResult": {}}
            )
        readable = (
            patch(
                "plane.bgtasks.copy_s3_object.can_read_file_asset",
                side_effect=lambda user_id, asset: str(asset.id) != str(second.id),
            )
            if reason == "unreadable"
            else nullcontext()
        )
        with (
            readable,
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
            patch("plane.bgtasks.copy_s3_object.log") as log,
        ):
            copy_s3_objects_of_description_and_assets(
                "ISSUE", issue.id, project.id, "test-workspace", create_user.id, max_copies=2
            )

        html = Issue.objects.get(id=issue.id).description_html
        assert html.count("<image-component") == 1
        assert str(second.id) not in html
        assert str(file_asset.id) not in html
        assert any("assets-dropped" in call.args[0] for call in log.warning.call_args_list)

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


def _task_calls(tree):
    """Calls of the task: direct, ``.delay``, ``.s``/``.si`` and ``.apply_async``."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name == TASK:
            yield "call", node
        elif isinstance(func, ast.Attribute) and func.attr in {"delay", "s", "si", "apply_async"}:
            target = func.value
            target_name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
            if target_name == TASK:
                yield func.attr, node


@pytest.mark.unit
def test_every_caller_passes_max_copies():
    """No caller may queue the copy without a bound (FORK.md row 220).

    TODO(next release): drop the task's compatibility path for tasks queued
    without ``max_copies`` and make ``copy_assets`` refuse ``None``.
    """
    root = Path(__file__).resolve().parents[3]
    found = []
    for path in root.rglob("*.py"):
        if "tests" in path.relative_to(root).parts:
            continue
        source = path.read_text(encoding="utf-8")
        if TASK not in source:
            continue
        for kind, call in _task_calls(ast.parse(source, filename=str(path))):
            where = f"{path.relative_to(root)}:{call.lineno}"
            found.append(where)
            if kind == "apply_async":
                kwargs = next((k.value for k in call.keywords if k.arg == "kwargs"), None)
                assert isinstance(kwargs, ast.Dict), f"{where}: apply_async needs a literal kwargs dict"
                keys = {k.value for k in kwargs.keys if isinstance(k, ast.Constant)}
                assert "max_copies" in keys, f"{where}: max_copies not passed"
            else:
                assert any(k.arg == "max_copies" for k in call.keywords), f"{where}: max_copies not passed"
    assert found, "the scan found no caller; it is not looking where the callers are"
