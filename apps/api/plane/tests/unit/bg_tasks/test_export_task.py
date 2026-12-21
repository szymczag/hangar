# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest
from django.test import override_settings

from plane.bgtasks.export_task import _public_s3_endpoint


@pytest.mark.unit
class TestPublicS3Endpoint:
    @override_settings(
        AWS_S3_PUBLIC_ENDPOINT_URL="https://objects.example.com",
        AWS_S3_URL_PROTOCOL="https:",
        AWS_S3_CUSTOM_DOMAIN="hangar.example.com/hangar",
    )
    def test_explicit_public_endpoint_takes_precedence(self):
        assert _public_s3_endpoint() == "https://objects.example.com"

    @override_settings(
        AWS_S3_PUBLIC_ENDPOINT_URL=None,
        AWS_S3_URL_PROTOCOL="https:",
        AWS_S3_CUSTOM_DOMAIN="hangar.example.com/uploads",
    )
    def test_legacy_application_origin_fallback_is_preserved(self):
        assert _public_s3_endpoint() == "https://hangar.example.com/"


@pytest.mark.unit
@pytest.mark.django_db
class TestExportObjectIsPrivate:
    """The export file is never written with a public ACL, on MinIO or S3.

    The presigned URL recorded on the export is the only read path.
    """

    @pytest.mark.parametrize("use_minio", [True, False])
    def test_the_upload_sets_no_acl(self, use_minio, workspace, create_user):
        import io
        from unittest import mock

        from plane.bgtasks.export_task import upload_to_s3
        from plane.db.models import ExporterHistory

        exporter = ExporterHistory.objects.create(workspace=workspace, initiated_by=create_user, provider="csv")
        client = mock.Mock()
        client.generate_presigned_url.return_value = "https://objects.example.com/signed"
        with (
            override_settings(
                USE_MINIO=use_minio,
                AWS_S3_ENDPOINT_URL="https://objects.example.com",
                AWS_S3_PUBLIC_ENDPOINT_URL="https://objects.example.com",
            ),
            mock.patch("plane.bgtasks.export_task.boto3.client", return_value=client),
        ):
            upload_to_s3(io.BytesIO(b"zip"), workspace.id, exporter.token, workspace.slug)

        client.upload_fileobj.assert_called_once()
        extra_args = client.upload_fileobj.call_args.kwargs["ExtraArgs"]
        assert extra_args == {"ContentType": "application/zip"}
        assert client.generate_presigned_url.call_args.args[0] == "get_object"
        exporter.refresh_from_db()
        assert exporter.status == "completed"
        assert exporter.url == "https://objects.example.com/signed"

    def test_the_object_key_carries_the_full_export_token(self, workspace, create_user):
        import io
        from unittest import mock

        from plane.bgtasks.export_task import upload_to_s3
        from plane.db.models import ExporterHistory

        exporter = ExporterHistory.objects.create(workspace=workspace, initiated_by=create_user, provider="csv")
        client = mock.Mock()
        client.generate_presigned_url.return_value = "https://objects.example.com/signed"
        with (
            override_settings(USE_MINIO=False, AWS_S3_ENDPOINT_URL="https://objects.example.com"),
            mock.patch("plane.bgtasks.export_task.boto3.client", return_value=client),
        ):
            upload_to_s3(io.BytesIO(b"zip"), workspace.id, exporter.token, workspace.slug)

        key = client.upload_fileobj.call_args.args[2]
        assert key.startswith(f"{workspace.id}/export-{workspace.slug}-{exporter.token}-")
        exporter.refresh_from_db()
        assert exporter.key == key


@pytest.mark.unit
@pytest.mark.django_db
@pytest.mark.parametrize("aws_region, region_name", [("eu-central-1", "eu-central-1"), ("", None)])
def test_export_client_with_endpoint_signs_for_the_configured_region(workspace, create_user, aws_region, region_name):
    """With an S3 endpoint set, the download link is signed for AWS_REGION (boto3's default when empty)."""
    import io
    from unittest import mock

    from plane.bgtasks.export_task import upload_to_s3
    from plane.db.models import ExporterHistory

    exporter = ExporterHistory.objects.create(workspace=workspace, initiated_by=create_user, provider="json")
    client = mock.Mock()
    client.generate_presigned_url.return_value = "https://objects.example.com/signed"
    with (
        override_settings(
            USE_MINIO=False, AWS_S3_ENDPOINT_URL="https://s3.eu-central-1.amazonaws.com", AWS_REGION=aws_region
        ),
        mock.patch("plane.bgtasks.export_task.boto3.client", return_value=client) as boto3_client,
    ):
        upload_to_s3(io.BytesIO(b"zip"), workspace.id, exporter.token, workspace.slug)

    assert boto3_client.call_args.kwargs["endpoint_url"] == "https://s3.eu-central-1.amazonaws.com"
    assert boto3_client.call_args.kwargs["region_name"] == region_name
