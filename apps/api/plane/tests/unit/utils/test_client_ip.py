# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The one reading of the client address (FORK.md row 226).

Logs, API activity logs, session and sign-in records, the runner audit trail
and every DRF throttle read the address through plane.utils.ip_address. The
leftmost X-Forwarded-For entry, which the client writes, is never used.
"""

import pytest
from django.conf import settings
from django.test import RequestFactory, override_settings
from django.urls import get_resolver
from rest_framework.throttling import AnonRateThrottle, BaseThrottle, SimpleRateThrottle, UserRateThrottle

from plane.ext.runner.views import audit_context_from_request
from plane.utils.ip_address import get_client_ip, throttle_get_ident, throttle_ident

pytestmark = pytest.mark.unit

PEER = "10.0.0.5"  # the proxy (or client) on the other end of the TCP connection
SPOOF = "198.51.100.66"  # what a client writes into the header itself
CLIENT = "203.0.113.7"  # what the first trusted proxy saw
EDGE = "192.0.2.20"  # an outer load balancer's view, one hop further out


def _request(forwarded_for=None, remote_addr=PEER):
    meta = {}
    if forwarded_for is not None:
        meta["HTTP_X_FORWARDED_FOR"] = forwarded_for
    request = RequestFactory().get("/", **meta)
    if remote_addr is None:
        request.META.pop("REMOTE_ADDR", None)
    else:
        request.META["REMOTE_ADDR"] = remote_addr
    return request


def _num_proxies(value):
    rest_framework = {key: val for key, val in settings.REST_FRAMEWORK.items() if key != "NUM_PROXIES"}
    if value is not None:
        rest_framework["NUM_PROXIES"] = value
    return override_settings(REST_FRAMEWORK=rest_framework)


class TestNumProxiesSet:
    def test_zero_uses_the_peer_and_ignores_the_header(self):
        with _num_proxies(0):
            assert get_client_ip(_request(f"{SPOOF}, {CLIENT}")) == PEER
            assert throttle_ident(_request(f"{SPOOF}, {CLIENT}")) == PEER

    def test_one_uses_the_entry_the_proxy_appended(self):
        with _num_proxies(1):
            request = _request(f"{SPOOF}, {CLIENT}")
            assert get_client_ip(request) == CLIENT
            assert throttle_ident(request) == CLIENT

    def test_two_uses_the_entry_the_outer_proxy_appended(self):
        with _num_proxies(2):
            request = _request(f"{SPOOF}, {CLIENT}, {EDGE}")
            assert get_client_ip(request) == CLIENT
            assert throttle_ident(request) == CLIENT

    @pytest.mark.parametrize("num_proxies", [1, 2])
    def test_a_spoofed_leftmost_entry_is_never_the_address(self, num_proxies):
        with _num_proxies(num_proxies):
            header = ", ".join([SPOOF] * 20 + [CLIENT] + [EDGE] * (num_proxies - 1))
            assert get_client_ip(_request(header)) == CLIENT

    def test_fewer_entries_than_proxies_takes_the_leftmost_as_drf_does(self):
        # Only reachable when NUM_PROXIES is larger than the real chain.
        with _num_proxies(3):
            assert get_client_ip(_request(f"{CLIENT}, {EDGE}")) == CLIENT

    def test_without_the_header_the_peer_is_used(self):
        with _num_proxies(1):
            assert get_client_ip(_request()) == PEER
            assert throttle_ident(_request()) == PEER

    def test_ipv6_is_canonicalised(self):
        with _num_proxies(1):
            assert get_client_ip(_request(f"{SPOOF}, 2001:DB8:0:0::1")) == "2001:db8::1"


class TestNumProxiesUnset:
    def test_the_recorded_address_is_the_rightmost_entry(self):
        with _num_proxies(None):
            assert get_client_ip(_request(f"{SPOOF}, {CLIENT}")) == CLIENT

    def test_a_spoofed_leftmost_entry_is_never_the_address(self):
        with _num_proxies(None):
            assert get_client_ip(_request(f"{SPOOF}, {SPOOF}, {CLIENT}")) == CLIENT

    def test_without_the_header_the_peer_is_used(self):
        with _num_proxies(None):
            assert get_client_ip(_request()) == PEER

    def test_the_throttle_keeps_drfs_whole_header_key(self):
        # FORK.md row 220: no default proxy count for the per-address limits.
        with _num_proxies(None):
            assert throttle_ident(_request(f"{SPOOF}, {CLIENT}")) == f"{SPOOF},{CLIENT}"
            assert throttle_ident(_request()) == PEER


class TestMalformedValues:
    @pytest.mark.parametrize(
        "header",
        [
            "",
            " ",
            ",",
            f"{SPOOF},",
            f"{SPOOF}, not-an-ip",
            f"{SPOOF}, 203.0.113.7:443",
            f"{SPOOF}, 999.1.1.1",
            f"{SPOOF}, unknown",
            f"{SPOOF}, " + "1" * 10000,
            "\x00",
        ],
    )
    @pytest.mark.parametrize("num_proxies", [None, 1])
    def test_a_malformed_entry_falls_back_to_the_peer(self, header, num_proxies):
        with _num_proxies(num_proxies):
            assert get_client_ip(_request(header)) == PEER

    @pytest.mark.parametrize("header", [f"{SPOOF}, nonsense", f"{SPOOF},,"])
    def test_the_throttle_falls_back_to_the_peer_too(self, header):
        with _num_proxies(1):
            assert throttle_ident(_request(header)) == PEER

    def test_a_long_header_is_read_from_the_right(self):
        with _num_proxies(1):
            header = ",".join(["x" * 50] * 20000 + [CLIENT])
            assert get_client_ip(_request(header)) == CLIENT

    @pytest.mark.parametrize("remote_addr", [None, "", "unix-socket", "300.0.0.1"])
    def test_no_valid_address_at_all_is_empty_not_an_error(self, remote_addr):
        with _num_proxies(1):
            assert get_client_ip(_request("garbage", remote_addr=remote_addr)) == ""
            assert get_client_ip(_request(remote_addr=remote_addr)) == ""

    @pytest.mark.parametrize("value", [-1, 11, "1", True, 1.0])
    def test_a_num_proxies_set_outside_the_settings_check_counts_as_unset(self, value):
        with _num_proxies(value):
            request = _request(f"{SPOOF}, {CLIENT}")
            assert get_client_ip(request) == CLIENT
            assert throttle_ident(request) == f"{SPOOF},{CLIENT}"


def _all_subclasses(cls):
    for subclass in cls.__subclasses__():
        yield subclass
        yield from _all_subclasses(subclass)


class TestEveryThrottleAgrees:
    def test_drf_throttles_read_the_shared_helper(self):
        assert BaseThrottle.get_ident is throttle_get_ident
        for cls in (SimpleRateThrottle, AnonRateThrottle, UserRateThrottle):
            assert cls.get_ident is throttle_get_ident

    def test_no_hangar_throttle_reads_the_address_another_way(self):
        # Loading the URL configuration imports every view and its throttles.
        assert get_resolver().url_patterns
        throttles = list(_all_subclasses(BaseThrottle))
        assert any(cls.__module__.startswith("plane.") for cls in throttles)
        overriding = [cls for cls in throttles if cls.get_ident is not throttle_get_ident]
        assert overriding == []

    def test_a_throttle_and_the_request_log_name_the_same_address(self):
        with _num_proxies(1):
            request = _request(f"{SPOOF}, {CLIENT}")
            assert AnonRateThrottle().get_ident(request) == get_client_ip(request) == CLIENT


class TestRunnerAudit:
    def test_the_audit_trail_records_the_shared_address(self):
        with _num_proxies(1):
            context = audit_context_from_request(_request(f"{SPOOF}, {CLIENT}"))
        assert context.source_ip == CLIENT

    def test_no_valid_address_records_none(self):
        with _num_proxies(0):
            context = audit_context_from_request(_request(remote_addr="not-an-ip"))
        assert context.source_ip is None
