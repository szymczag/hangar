# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Bulk cache invalidation (plane.utils.cache.invalidate_cache_directly).

``multiple=True`` deletes every cached response whose key contains the computed key, walking the
keyspace with SCAN rather than KEYS. Glob characters in the computed key match
only themselves.
"""

from unittest import mock

import pytest
from django.core.cache import cache

from plane.utils.cache import generate_cache_key, invalidate_cache_directly


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.unit
class TestInvalidateMultiple:
    def test_deletes_every_key_containing_the_key(self):
        cache.set(generate_cache_key("/api/users/me/workspaces/"), 1)
        cache.set(generate_cache_key("/api/users/me/workspaces/:user-1"), 1)
        cache.set(generate_cache_key("/api/users/me/settings/"), 1)

        invalidate_cache_directly(path="/api/users/me/workspaces/", user=False, multiple=True)

        assert cache.get(generate_cache_key("/api/users/me/workspaces/")) is None
        assert cache.get(generate_cache_key("/api/users/me/workspaces/:user-1")) is None
        assert cache.get(generate_cache_key("/api/users/me/settings/")) == 1

    @pytest.mark.parametrize("key", ["a*b", "a?b", "a[xy]b", "a\\b", "a]b"])
    def test_glob_characters_match_only_themselves(self, key):
        cache.set(generate_cache_key(key), "target")
        for other in ("aXb", "ab", "axb", "ayb", "a/b", "a\\\\b", "aZZb"):
            if other != key:
                cache.set(generate_cache_key(other), "kept")

        invalidate_cache_directly(path=key, user=False, multiple=True)

        assert cache.get(generate_cache_key(key)) is None
        for other in ("aXb", "ab", "axb", "ayb", "a/b", "a\\\\b", "aZZb"):
            if other != key:
                assert cache.get(generate_cache_key(other)) == "kept", other

    def test_scans_and_never_lists_keys(self):
        with (
            mock.patch.object(cache, "keys", side_effect=AssertionError("KEYS used")) as keys,
            mock.patch.object(cache, "delete_pattern", wraps=cache.delete_pattern) as delete_pattern,
        ):
            invalidate_cache_directly(path="/api/users/me/*", user=False, multiple=True)

        keys.assert_not_called()
        delete_pattern.assert_called_once_with("response:*/api/users/me/\\**")

    def test_single_key_is_deleted_exactly(self):
        cache.set(generate_cache_key("/api/users/me/"), 1)
        cache.set(generate_cache_key("/api/users/me/:extra"), 1)

        invalidate_cache_directly(path="/api/users/me/", user=False)

        assert cache.get(generate_cache_key("/api/users/me/")) is None
        assert cache.get(generate_cache_key("/api/users/me/:extra")) == 1
