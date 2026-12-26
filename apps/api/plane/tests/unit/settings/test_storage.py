# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import os
from unittest.mock import Mock, patch
import pytest
from plane.settings.storage import S3Storage


@pytest.mark.unit
class TestS3StorageEndpoints:
    @patch.dict(
        os.environ,
        {
            "AWS_S3_ENDPOINT_URL": "http://object-storage:8333",
            "AWS_S3_PUBLIC_ENDPOINT_URL": "https://hangar.example.com",
            "USE_MINIO": "1",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_presigning_uses_explicit_public_endpoint_but_storage_uses_internal(self, mock_boto3):
        internal_client = Mock()
        public_client = Mock()
        mock_boto3.client.side_effect = [internal_client, public_client]
        request = Mock()

        storage = S3Storage(request=request)
        storage.get_object_metadata("workspace/asset.png")
        storage.generate_presigned_url("workspace/asset.png")

        assert mock_boto3.client.call_args_list[0].kwargs["endpoint_url"] == "http://object-storage:8333"
        assert mock_boto3.client.call_args_list[1].kwargs["endpoint_url"] == "https://hangar.example.com"
        internal_client.head_object.assert_called_once()
        public_client.generate_presigned_url.assert_called_once()
        request.get_host.assert_not_called()

    @patch.dict(
        os.environ,
        {
            "AWS_S3_ENDPOINT_URL": "http://object-storage:8333",
            "USE_MINIO": "1",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_single_internal_client_is_used_without_a_distinct_public_endpoint(self, mock_boto3):
        storage = S3Storage()

        assert mock_boto3.client.call_count == 1
        assert mock_boto3.client.call_args.kwargs["endpoint_url"] == "http://object-storage:8333"
        assert storage.s3_presign_client is storage.s3_client

    @patch.dict(
        os.environ,
        {
            "AWS_S3_ENDPOINT_URL": "http://object-storage:8333",
            "USE_MINIO": "1",
            "WEB_URL": "https://trusted.example.com",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_minio_fallback_uses_trusted_web_url_and_ignores_request_host(self, mock_boto3):
        internal_client = Mock()
        public_client = Mock()
        mock_boto3.client.side_effect = [internal_client, public_client]
        request = Mock()
        request.get_host.return_value = "169.254.169.254"

        storage = S3Storage(request=request)
        storage.get_object_metadata("workspace/asset.png")
        storage.generate_presigned_post("workspace/asset.png", "image/png", 32)

        assert mock_boto3.client.call_args_list[0].kwargs["endpoint_url"] == "http://object-storage:8333"
        assert mock_boto3.client.call_args_list[1].kwargs["endpoint_url"] == "https://trusted.example.com"
        internal_client.head_object.assert_called_once()
        public_client.generate_presigned_post.assert_called_once()
        request.get_host.assert_not_called()

    @pytest.mark.parametrize(
        "flag, expected",
        [("1", "https://hangar.example.com"), ("0", "http://hangar.example.com")],
    )
    @patch("plane.settings.storage.boto3")
    def test_minio_fallback_honours_endpoint_ssl_flag(self, mock_boto3, flag, expected):
        """MINIO_ENDPOINT_SSL=1 presigns on https when TLS ends at a proxy and WEB_URL stays on http."""
        env = {
            "AWS_S3_ENDPOINT_URL": "http://object-storage:8333",
            "USE_MINIO": "1",
            "WEB_URL": "http://hangar.example.com",
            "MINIO_ENDPOINT_SSL": flag,
        }
        with patch.dict(os.environ, env, clear=True):
            S3Storage()

        assert mock_boto3.client.call_args_list[1].kwargs["endpoint_url"] == expected

    @patch("plane.settings.storage.boto3")
    def test_delete_files_fails_on_partial_object_storage_errors(self, mock_boto3):
        mock_boto3.client.return_value.delete_objects.return_value = {
            "Deleted": [{"Key": "first"}],
            "Errors": [{"Key": "second", "Code": "AccessDenied"}],
        }
        storage = S3Storage()

        assert storage.delete_files(["first", "second"]) is False


@pytest.mark.unit
class TestS3StorageSignedURLExpiration:
    """Test the configurable signed URL expiration in S3Storage"""

    @patch.dict(os.environ, {}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_default_expiration_without_env_variable(self, mock_boto3):
        """Test that default expiration is 3600 seconds when env variable is not set"""
        # Mock the boto3 client
        mock_boto3.client.return_value = Mock()

        # Create S3Storage instance without SIGNED_URL_EXPIRATION env variable
        storage = S3Storage()

        # Assert default expiration is 3600
        assert storage.signed_url_expiration == 3600

    @patch.dict(os.environ, {"SIGNED_URL_EXPIRATION": "30"}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_custom_expiration_with_env_variable(self, mock_boto3):
        """Test that expiration is read from SIGNED_URL_EXPIRATION env variable"""
        # Mock the boto3 client
        mock_boto3.client.return_value = Mock()

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=30
        storage = S3Storage()

        # Assert expiration is 30
        assert storage.signed_url_expiration == 30

    @patch.dict(os.environ, {"SIGNED_URL_EXPIRATION": "300"}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_custom_expiration_multiple_values(self, mock_boto3):
        """Test that expiration works with different custom values"""
        # Mock the boto3 client
        mock_boto3.client.return_value = Mock()

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=300
        storage = S3Storage()

        # Assert expiration is 300
        assert storage.signed_url_expiration == 300

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_post_uses_default_expiration(self, mock_boto3):
        """Test that generate_presigned_post uses the configured default expiration"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_post.return_value = {
            "url": "https://test-url.com",
            "fields": {},
        }
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance
        storage = S3Storage()

        # Call generate_presigned_post without explicit expiration
        storage.generate_presigned_post("test-object", "image/png", 1024)

        # Assert that the boto3 method was called with the default expiration (3600)
        mock_s3_client.generate_presigned_post.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_post.call_args[1]
        assert call_kwargs["ExpiresIn"] == 3600

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
            "SIGNED_URL_EXPIRATION": "60",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_post_uses_custom_expiration(self, mock_boto3):
        """Test that generate_presigned_post uses custom expiration from env variable"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_post.return_value = {
            "url": "https://test-url.com",
            "fields": {},
        }
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=60
        storage = S3Storage()

        # Call generate_presigned_post without explicit expiration
        storage.generate_presigned_post("test-object", "image/png", 1024)

        # Assert that the boto3 method was called with custom expiration (60)
        mock_s3_client.generate_presigned_post.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_post.call_args[1]
        assert call_kwargs["ExpiresIn"] == 60

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_url_uses_default_expiration(self, mock_boto3):
        """Test that generate_presigned_url uses the configured default expiration"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_url.return_value = "https://test-url.com"
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance
        storage = S3Storage()

        # Call generate_presigned_url without explicit expiration
        storage.generate_presigned_url("test-object")

        # Assert that the boto3 method was called with the default expiration (3600)
        mock_s3_client.generate_presigned_url.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_url.call_args[1]
        assert call_kwargs["ExpiresIn"] == 3600

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
            "SIGNED_URL_EXPIRATION": "30",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_url_uses_custom_expiration(self, mock_boto3):
        """Test that generate_presigned_url uses custom expiration from env variable"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_url.return_value = "https://test-url.com"
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=30
        storage = S3Storage()

        # Call generate_presigned_url without explicit expiration
        storage.generate_presigned_url("test-object")

        # Assert that the boto3 method was called with custom expiration (30)
        mock_s3_client.generate_presigned_url.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_url.call_args[1]
        assert call_kwargs["ExpiresIn"] == 30

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
            "SIGNED_URL_EXPIRATION": "30",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_explicit_expiration_overrides_default(self, mock_boto3):
        """Test that explicit expiration parameter overrides the default"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_url.return_value = "https://test-url.com"
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=30
        storage = S3Storage()

        # Call generate_presigned_url with explicit expiration=120
        storage.generate_presigned_url("test-object", expiration=120)

        # Assert that the boto3 method was called with explicit expiration (120)
        mock_s3_client.generate_presigned_url.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_url.call_args[1]
        assert call_kwargs["ExpiresIn"] == 120


@pytest.mark.unit
class TestS3StorageObjectMetadata:
    """``get_object_metadata`` returns None for a missing object without reporting it."""

    @pytest.mark.parametrize("code, logged", [("404", False), ("NoSuchKey", False), ("403", True)])
    @patch("plane.settings.storage.log_exception")
    @patch("plane.settings.storage.boto3")
    def test_missing_object_is_not_logged(self, mock_boto3, mock_log, code, logged):
        from botocore.exceptions import ClientError

        client = Mock()
        client.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")
        mock_boto3.client.return_value = client

        assert S3Storage().get_object_metadata("ws/missing.png") is None
        assert mock_log.called is logged

    @pytest.mark.parametrize("use_minio", ["0", "1"])
    def test_only_a_request_gives_up_early_on_a_storage_that_does_not_answer(self, use_minio):
        """A request may hold a database connection meanwhile; a task that gives up can lose an image."""
        env = {"USE_MINIO": use_minio, "AWS_REGION": "eu-central-1", "AWS_S3_ENDPOINT_URL": "http://storage.invalid"}
        with patch.dict(os.environ, env, clear=True):
            in_request = S3Storage(request=Mock()).s3_client.meta.config
            in_task = S3Storage().s3_client.meta.config

        assert (in_request.connect_timeout, in_request.read_timeout) == (5, 30)
        assert in_request.retries["total_max_attempts"] == 2
        assert (in_task.connect_timeout, in_task.read_timeout) == (60, 60)
        assert "total_max_attempts" not in (in_task.retries or {})
