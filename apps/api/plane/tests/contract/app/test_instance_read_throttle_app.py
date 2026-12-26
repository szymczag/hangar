# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Page loads must not use up the anonymous budget (#751).

Every full page load reads GET /api/instances/, and a signed-out one also
GET /api/maintenance/. Both counted against the 30 anonymous requests a minute
that one address gets for every endpoint, also for signed-in people, so the
31st load was refused. They have a budget of their own now.
"""

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from plane.license.models import Instance

INSTANCE_URL = "/api/instances/"
MAINTENANCE_URL = "/api/maintenance/"
# Anonymous, on the default throttle: an unknown board answers 404 until the
# anonymous budget is spent, then 429.
OTHER_ANONYMOUS_URL = "/api/public/anchor/no-such-board/settings/"
DEFAULT_ANON_LIMIT = 30
ADDRESS = "203.0.113.7"


@pytest.fixture(autouse=True)
def _fresh_cache(db):
    cache.clear()
    Instance.objects.create(
        instance_name="Corp Hangar",
        instance_id="instance-751",
        current_version="0.0.0",
        latest_version="0.0.0",
        last_checked_at="2026-01-01T00:00:00Z",
        namespace="corp",
        is_setup_done=True,
    )
    yield
    cache.clear()


@pytest.fixture
def rates(monkeypatch):
    """The shipped anonymous rate, whatever the environment of the run says."""
    values = {**SimpleRateThrottle.THROTTLE_RATES, "anon": f"{DEFAULT_ANON_LIMIT}/minute"}
    monkeypatch.setattr(SimpleRateThrottle, "THROTTLE_RATES", values)
    return values


def _client(address=ADDRESS):
    return APIClient(REMOTE_ADDR=address)


def _statuses(client, url, count):
    return [client.get(url).status_code for _ in range(count)]


@pytest.mark.contract
class TestInstanceReadThrottle:
    def test_more_than_thirty_page_loads_in_a_minute_succeed(self, rates):
        client = _client()
        for _ in range(DEFAULT_ANON_LIMIT + 1):
            assert client.get(INSTANCE_URL).status_code == 200
            assert client.get(MAINTENANCE_URL).status_code == 200

    def test_both_reads_share_one_limit_of_their_own(self, rates):
        rates["instance_read"] = "3/minute"
        client = _client()

        assert _statuses(client, INSTANCE_URL, 2) == [200, 200]
        assert _statuses(client, MAINTENANCE_URL, 2) == [200, 429]
        refused = client.get(INSTANCE_URL)

        assert refused.status_code == 429
        assert 1 <= int(refused["Retry-After"]) <= 60
        assert _client("203.0.113.8").get(INSTANCE_URL).status_code == 200

    def test_page_loads_leave_the_budget_of_other_anonymous_endpoints_alone(self, rates):
        client = _client()
        _statuses(client, INSTANCE_URL, DEFAULT_ANON_LIMIT)
        _statuses(client, MAINTENANCE_URL, DEFAULT_ANON_LIMIT)

        statuses = _statuses(client, OTHER_ANONYMOUS_URL, DEFAULT_ANON_LIMIT + 1)

        assert statuses == [404] * DEFAULT_ANON_LIMIT + [429]
        # And the other way round.
        assert client.get(INSTANCE_URL).status_code == 200

    def test_other_methods_of_the_instance_view_keep_the_anonymous_limit(self, rates):
        client = _client()
        assert _statuses(client, OTHER_ANONYMOUS_URL, DEFAULT_ANON_LIMIT)[-1] == 404

        assert client.options(INSTANCE_URL).status_code == 429
        assert client.get(INSTANCE_URL).status_code == 200

    def test_the_address_is_the_one_every_throttle_uses(self, rates, settings):
        settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
        rates["instance_read"] = "1/minute"
        client = _client()

        def load(forwarded_for):
            return client.get(INSTANCE_URL, HTTP_X_FORWARDED_FOR=forwarded_for).status_code

        assert load("192.0.2.1, 198.51.100.1") == 200
        # What the client wrote to the left of the proxy's entry buys nothing.
        assert load("192.0.2.2, 198.51.100.1") == 429
        assert load("192.0.2.1, 198.51.100.2") == 200

    def test_a_cached_read_costs_no_query(self, rates, django_assert_num_queries):
        """What makes the higher default affordable."""
        client = _client()
        client.get(INSTANCE_URL)
        client.get(MAINTENANCE_URL)

        with django_assert_num_queries(0):
            assert client.get(INSTANCE_URL).status_code == 200
            assert client.get(MAINTENANCE_URL).status_code == 200
