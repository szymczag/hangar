# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Bulk cache invalidation (plane.utils.cache.invalidate_cache_directly).

``multiple=True`` deletes every key that contains the computed key, walking the
keyspace with SCAN rather than KEYS. Glob characters in the computed key match
only themselves.
"""

from unittest import mock

import pytest
from django.core.cache import cache

from plane.utils.cache import invalidate_cache_directly


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.unit
class TestInvalidateMultiple:
    def test_deletes_every_key_containing_the_key(self):
        cache.set("/api/users/me/workspaces/", 1)
        cache.set("/api/users/me/workspaces/:user-1", 1)
        cache.set("/api/users/me/settings/", 1)

        invalidate_cache_directly(path="/api/users/me/workspaces/", user=False, multiple=True)

        assert cache.get("/api/users/me/workspaces/") is None
        assert cache.get("/api/users/me/workspaces/:user-1") is None
        assert cache.get("/api/users/me/settings/") == 1

    @pytest.mark.parametrize("key", ["a*b", "a?b", "a[xy]b", "a\\b", "a]b"])
    def test_glob_characters_match_only_themselves(self, key):
        cache.set(key, "target")
        for other in ("aXb", "ab", "axb", "ayb", "a/b", "a\\\\b", "aZZb"):
            if other != key:
                cache.set(other, "kept")

        invalidate_cache_directly(path=key, user=False, multiple=True)

        assert cache.get(key) is None
        for other in ("aXb", "ab", "axb", "ayb", "a/b", "a\\\\b", "aZZb"):
            if other != key:
                assert cache.get(other) == "kept", other

    def test_scans_and_never_lists_keys(self):
        with (
            mock.patch.object(cache, "keys", side_effect=AssertionError("KEYS used")) as keys,
            mock.patch.object(cache, "delete_pattern", wraps=cache.delete_pattern) as delete_pattern,
        ):
            invalidate_cache_directly(path="/api/users/me/*", user=False, multiple=True)

        keys.assert_not_called()
        delete_pattern.assert_called_once_with("*/api/users/me/\\**")

    def test_single_key_is_deleted_exactly(self):
        cache.set("/api/users/me/", 1)
        cache.set("/api/users/me/:extra", 1)

        invalidate_cache_directly(path="/api/users/me/", user=False)

        assert cache.get("/api/users/me/") is None
        assert cache.get("/api/users/me/:extra") == 1
