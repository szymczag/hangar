# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What an API start removes from Valkey, and what it leaves (FORK.md row 330)."""

import json
import shlex
import uuid
from io import StringIO
from pathlib import Path
from unittest import mock

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import RequestFactory
from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework.response import Response

from plane.app.views.user.base import email_update_code_pointer
from plane.authentication import account_throttle
from plane.ext.auth.views.saml import _relay_claim_key, _relay_key
from plane.settings.redis import redis_instance
from plane.throttles.instance import InstanceReadThrottle
from plane.utils.cache import cache_response, invalidate_cache_directly

BIN = Path(settings.BASE_DIR).parent / "bin"
ENTRYPOINTS = ["docker-entrypoint-api.sh", "docker-entrypoint-api-local.sh"]
EMAIL = "person@example.com"


@pytest.fixture(autouse=True)
def _empty_cache():
    cache.clear()
    yield
    cache.clear()


def start_command(entrypoint):
    """The arguments the script gives to ``manage.py clear_cache``."""
    lines = [line.strip() for line in (BIN / entrypoint).read_text().splitlines()]
    commands = [line for line in lines if line.startswith("python manage.py clear_cache")]
    assert len(commands) == 1
    return shlex.split(commands[0])[2:]


def run(*command):
    output = StringIO()
    call_command(*command, stdout=output)
    return output.getvalue()


def cached_view(path):
    """A cached view with a body that differs at every real call."""

    @cache_response(60, user=False)
    def view(instance, request):
        return Response({"body": uuid.uuid4().hex})

    def get():
        request = RequestFactory().get(path)
        request.user = AnonymousUser()
        return view(None, request).data["body"]

    return get


def write_state():
    """One key of each kind of state that must outlive a start, written the way the API does."""
    redis = redis_instance()
    redis.set(f"magic_{EMAIL}", json.dumps({"email": EMAIL, "token": "12345678"}), ex=600)
    redis.set(f"magic_{EMAIL}:verify_attempts", 2, ex=600)
    code_key = f"magic_email_update_1_{EMAIL}"
    cache.set(code_key, json.dumps({"token": "87654321"}), timeout=600)
    cache.set(email_update_code_pointer(EMAIL, "87654321"), code_key, timeout=600)
    cache.add(f"email_update_issued:{EMAIL}", 1, timeout=600)
    account_throttle.spend("account", EMAIL)
    request = RequestFactory().get("/")
    request.user = AnonymousUser()
    InstanceReadThrottle().allow_request(request, None)
    cache.set(_relay_key("a" * 32), {"request_id": "1"}, 600)
    cache.add(_relay_claim_key("b" * 32), "1", 600)
    cache.add("ext:saml:assertion:1", "1", 600)
    cache.set("unbound-image-sweep:cursor", str(uuid.uuid4()), None)


def stored():
    redis = redis_instance()
    return {key: (redis.dump(key), redis.ttl(key) > 0) for key in redis.keys("*")}


@pytest.mark.unit
@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
class TestStart:
    def test_everything_but_cached_responses_survives(self, entrypoint):
        write_state()
        before = stored()
        assert len(before) == 11
        cached_view("/api/instances/")()
        assert len(stored()) == 12

        run(*start_command(entrypoint))

        assert stored() == before

    def test_cached_responses_are_gone(self, entrypoint):
        view = cached_view("/api/instances/")
        first = view()
        assert view() == first

        run(*start_command(entrypoint))

        assert view() != first

    def test_many_cached_responses_are_gone_without_listing_keys(self, entrypoint):
        for number in range(2500):
            cached_view(f"/api/workspaces/w{number}/labels/")()
        write_state()

        with mock.patch.object(cache, "keys", side_effect=AssertionError("KEYS used")):
            run(*start_command(entrypoint))

        assert len(stored()) == 11

    @pytest.mark.parametrize("error", [ConnectionInterrupted(None), RedisConnectionError("refused")])
    def test_the_start_goes_on_without_valkey(self, entrypoint, error):
        with (
            mock.patch.object(cache, "delete_pattern", side_effect=error),
            mock.patch.object(cache, "clear", side_effect=error),
        ):
            assert "Failed to clear cache" in run(*start_command(entrypoint))


@pytest.mark.unit
class TestByHand:
    def test_without_an_option_everything_goes(self):
        write_state()
        cached_view("/api/instances/")()

        run("clear_cache")

        assert stored() == {}

    def test_a_key_is_removed_alone(self):
        cache.set("one", 1)
        cache.set("two", 2)

        run("clear_cache", "--key", "one")

        assert cache.get("one") is None
        assert cache.get("two") == 2

    def test_a_cached_response_is_removed_by_its_path(self):
        instances, other = cached_view("/api/instances/"), cached_view("/api/other/")
        first, kept = instances(), other()

        run("clear_cache", "--key", "/api/instances/")

        assert instances() != first
        assert other() == kept

    def test_the_two_options_exclude_each_other(self):
        with pytest.raises(CommandError):
            run("clear_cache", "--key", "one", "--responses")


@pytest.mark.unit
class TestResponseKeys:
    def test_a_response_cached_under_the_old_name_is_not_read(self):
        cache.set("/api/instances/", {"data": {"body": "old"}, "status": 200}, 60)

        assert cached_view("/api/instances/")() != "old"

    @pytest.mark.parametrize("multiple", [False, True])
    def test_invalidation_finds_the_cached_response(self, multiple):
        view = cached_view("/api/instances/")
        first = view()

        invalidate_cache_directly(path="/api/instances/", user=False, multiple=multiple)

        assert view() != first

    def test_invalidation_leaves_other_keys_that_contain_the_path(self):
        cache.set("other:/api/instances/", 1)

        invalidate_cache_directly(path="/api/instances/", user=False, multiple=True)

        assert cache.get("other:/api/instances/") == 1
