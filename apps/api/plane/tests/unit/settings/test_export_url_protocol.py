# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""AWS_S3_URL_PROTOCOL, the scheme of export download links on the bundled object storage.

MINIO_ENDPOINT_SSL=1 forces https when TLS ends at a proxy and WEB_URL stays on
http. Without the flag the WEB_URL scheme is used.
"""

import importlib.util

import pytest

from plane.settings import common


def _load_common_settings():
    """Execute a fresh copy of common.py so module-level settings code re-runs against the current env."""
    spec = importlib.util.spec_from_file_location("plane.settings._common_under_test", common.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def minio_env(monkeypatch):
    monkeypatch.setenv("USE_MINIO", "1")
    monkeypatch.setenv("AWS_S3_ENDPOINT_URL", "http://object-storage:9000")
    monkeypatch.setenv("AWS_S3_BUCKET_NAME", "uploads")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "unit-test-secret-value")
    monkeypatch.setenv("WEB_URL", "http://hangar.example.com")
    monkeypatch.delenv("MINIO_ENDPOINT_SSL", raising=False)
    return monkeypatch


@pytest.mark.unit
class TestExportURLProtocol:
    def test_ssl_flag_forces_https_when_web_url_is_http(self, minio_env):
        minio_env.setenv("MINIO_ENDPOINT_SSL", "1")

        settings = _load_common_settings()

        assert settings.AWS_S3_URL_PROTOCOL == "https:"
        assert settings.AWS_S3_CUSTOM_DOMAIN == "hangar.example.com/uploads"

    @pytest.mark.parametrize("flag", ["0", None])
    def test_web_url_scheme_is_used_without_the_flag(self, minio_env, flag):
        if flag is not None:
            minio_env.setenv("MINIO_ENDPOINT_SSL", flag)

        settings = _load_common_settings()

        assert settings.AWS_S3_URL_PROTOCOL == "http:"

    def test_https_web_url_stays_https_without_the_flag(self, minio_env):
        minio_env.setenv("WEB_URL", "https://hangar.example.com")

        settings = _load_common_settings()

        assert settings.AWS_S3_URL_PROTOCOL == "https:"
