# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Each pytest-xdist worker gets its own Redis database (FORK.md row 245)."""

import os

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.cache import cache

from plane.settings import common
from plane.settings.redis import redis_instance
from plane.settings.test import xdist_redis_url


@pytest.mark.unit
class TestXdistRedisUrl:
    @pytest.mark.parametrize(
        ("worker", "expected"),
        [
            ("gw0", "redis://test-redis:6379/1"),
            ("gw1", "redis://test-redis:6379/2"),
            ("gw14", "redis://test-redis:6379/15"),
        ],
    )
    def test_worker_gets_its_own_database(self, worker, expected):
        assert xdist_redis_url("redis://test-redis:6379/", worker) == expected

    def test_replaces_a_database_already_in_the_url(self):
        assert xdist_redis_url("redis://:pw@cache:6379/0?x=1", "gw2") == "redis://:pw@cache:6379/3?x=1"

    @pytest.mark.parametrize("worker", ["", "master"])
    def test_serial_run_keeps_the_url(self, worker):
        assert xdist_redis_url("redis://test-redis:6379/", worker) == "redis://test-redis:6379/"

    # gw15 is the sixteenth worker and would need database 16 of a 0-15 server.
    @pytest.mark.parametrize(("worker", "database"), [("gw15", 16), ("gw20", 21)])
    def test_worker_beyond_the_last_database_is_refused(self, worker, database):
        with pytest.raises(
            ImproperlyConfigured,
            match=rf"^xdist worker {worker} needs Redis database {database}, but the server has 16 \(0-15\); lower -n",
        ):
            xdist_redis_url("redis://test-redis:6379/", worker)

    def test_no_url_stays_unset(self):
        assert xdist_redis_url(None, "gw0") is None


@pytest.mark.unit
def test_cache_and_raw_client_use_this_workers_database():
    """The cache and the raw client the rate limits use both follow the setting."""
    worker = os.environ.get("PYTEST_XDIST_WORKER", "")
    assert settings.REDIS_URL == xdist_redis_url(common.REDIS_URL, worker)
    assert settings.CACHES["default"]["LOCATION"] == settings.REDIS_URL
    if not settings.REDIS_URL:
        pytest.skip("REDIS_URL is not set")

    expected_db = int(worker[2:]) + 1 if worker.startswith("gw") else 0
    cache_db = cache.client.get_client().connection_pool.connection_kwargs.get("db", 0)
    with redis_instance() as client:
        raw_db = client.connection_pool.connection_kwargs.get("db", 0)
    assert (cache_db, raw_db) == (expected_db, expected_db)
