# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The one reading of the client address (FORK.md row 226).

Logs, API activity logs, session and sign-in records, the runner audit trail
and every DRF throttle read the address through plane.utils.ip_address. The
leftmost X-Forwarded-For entry, which the client writes, is never used.
"""

import secrets

import pytest
from django.conf import settings
from django.test import RequestFactory, override_settings
from django.urls import get_resolver
from rest_framework.throttling import AnonRateThrottle, BaseThrottle, SimpleRateThrottle, UserRateThrottle

from plane.ext.runner.views import audit_context_from_request
from plane.utils import ip_address
from plane.utils.ip_address import budget_address_key, get_client_ip, throttle_get_ident, throttle_ident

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
            f"{SPOOF}, 999.1.1.1",
            f"{SPOOF}, 203.0.113.7:99999999",
            f"{SPOOF}, [2001:db8::1",
            f"{SPOOF}, unknown",
            f"{SPOOF}, " + "1" * 10000,
            "\x00",
        ],
    )
    @pytest.mark.parametrize("num_proxies", [None, 1])
    def test_a_malformed_entry_falls_back_to_the_peer(self, header, num_proxies):
        with _num_proxies(num_proxies):
            assert get_client_ip(_request(header)) == PEER

    @pytest.mark.parametrize(
        "header, key",
        [
            (f"{SPOOF}, nonsense", "xff:nonsense"),
            (f"{SPOOF}, unknown", "xff:unknown"),
            (f"{SPOOF}, 999.1.1.1", "xff:999.1.1.1"),
            (f"{SPOOF}, _hidden", "xff:_hidden"),
            (f"{SPOOF}, not an\tip", "xff:notanip"),
            (f"{SPOOF}, " + "x" * 5000, "xff:" + "x" * 64),
        ],
    )
    def test_the_throttle_keys_on_the_entry_never_on_the_proxy(self, header, key):
        # REMOTE_ADDR is the proxy here: falling back to it would put every
        # client in one bucket.
        with _num_proxies(1):
            ident = throttle_ident(_request(header))
        assert ident == key
        assert ident != PEER
        assert len(ident) <= 68

    def test_different_unparsable_entries_get_different_buckets(self):
        with _num_proxies(1):
            assert throttle_ident(_request("a, client-one")) != throttle_ident(_request("a, client-two"))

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


class TestEntriesWithAPort:
    @pytest.mark.parametrize(
        "entry, address, key",
        [
            ("203.0.113.7:443", "203.0.113.7", "203.0.113.7"),
            ("203.0.113.7:1", "203.0.113.7", "203.0.113.7"),
            ("203.0.113.7:65535", "203.0.113.7", "203.0.113.7"),
            ("[2001:db8::1]:8443", "2001:db8::1", "2001:db8::/64"),
            ("[2001:DB8::1]", "2001:db8::1", "2001:db8::/64"),
            (" [2001:db8::1]:8443 ", "2001:db8::1", "2001:db8::/64"),
            ("[::ffff:203.0.113.7]:80", "203.0.113.7", "203.0.113.7"),
        ],
    )
    @pytest.mark.parametrize("num_proxies", [None, 1])
    def test_the_address_is_taken_from_host_and_port(self, entry, address, key, num_proxies):
        with _num_proxies(num_proxies):
            request = _request(f"{SPOOF}, {entry}")
            assert get_client_ip(request) == address
            if num_proxies is not None:
                assert throttle_ident(request) == key

    @pytest.mark.parametrize(
        "entry",
        [
            "[203.0.113.7]",
            "[203.0.113.7]:443",
            "[203.0.113.7%eth0]",
            "203.0.113.7:0",
            "203.0.113.7:00000",
            "203.0.113.7:65536",
            "203.0.113.7:99999",
            "[2001:db8::1]:0",
            "[2001:db8::1]:65536",
            "[2001:db8::1]:99999",
            "[2001:db8::1]:",
            "203.0.113.7:",
        ],
    )
    def test_brackets_hold_only_ipv6_and_ports_run_from_1_to_65535(self, entry):
        # Not an address: the recorded address falls back to the peer and the
        # throttle keys on the entry.
        with _num_proxies(1):
            request = _request(f"{SPOOF}, {entry}")
            assert get_client_ip(request) == PEER
            assert throttle_ident(request) == f"xff:{entry}"

    @pytest.mark.parametrize("num_proxies", [1, 2])
    def test_clients_behind_one_proxy_writing_ports_keep_their_own_buckets(self, num_proxies):
        tail = ", 192.0.2.20" * (num_proxies - 1)
        with _num_proxies(num_proxies):
            first = throttle_ident(_request(f"203.0.113.7:50000{tail}"))
            second = throttle_ident(_request(f"203.0.113.8:50001{tail}"))
        assert {first, second} == {"203.0.113.7", "203.0.113.8"}
        assert PEER not in {first, second}


class TestPlainAddresses:
    """A client address has no scope ID and fits the narrowest column (45)."""

    @pytest.mark.parametrize(
        "entry, address, key",
        [
            ("fe80::1%eth0", "fe80::1", "fe80::/64"),
            ("[fe80::1%25eth0]:443", "fe80::1", "fe80::/64"),
            ("fe80::1%" + "z" * 40, "fe80::1", "fe80::/64"),
            ("::ffff:203.0.113.7", "203.0.113.7", "203.0.113.7"),
            ("[::ffff:203.0.113.7]:80", "203.0.113.7", "203.0.113.7"),
            ("0000:0000:0000:0000:0000:0000:0000:0001", "::1", "::/64"),
            ("2001:0db8:0000:0000:0000:ff00:0042:8329", "2001:db8::ff00:42:8329", "2001:db8::/64"),
        ],
    )
    def test_scope_ids_are_dropped_and_mapped_addresses_become_ipv4(self, entry, address, key):
        with _num_proxies(1):
            assert get_client_ip(_request(f"{SPOOF}, {entry}")) == address
            assert throttle_ident(_request(f"{SPOOF}, {entry}")) == key

    @pytest.mark.parametrize(
        "entry",
        [
            "ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff",
            "1111:2222:3333:4444:5555:6666:7777:8888%" + "s" * 20,
            "[1111:2222:3333:4444:5555:6666:7777:8888]:65535",
            "255.255.255.255:65535",
            "::ffff:255.255.255.255",
        ],
    )
    def test_every_address_fits_the_narrowest_column(self, entry):
        with _num_proxies(1):
            address = get_client_ip(_request(f"{SPOOF}, {entry}"))
        assert address
        assert "%" not in address
        assert len(address) <= 39 <= 45

    def test_the_peer_is_plain_too(self):
        with _num_proxies(0):
            assert get_client_ip(_request(remote_addr="fe80::2%lo")) == "fe80::2"


class TestBoundedBeforeCharacterWork:
    """Every value read from the request is cut before it is looked at."""

    def test_a_non_address_entry_is_cut_before_it_is_filtered(self, monkeypatch):
        seen = []

        class Spy(str):
            def __getitem__(self, index):
                part = str.__getitem__(self, index)
                seen.append(len(part))
                return part

        monkeypatch.setattr(ip_address, "_forwarded_entry", lambda forwarded_for, from_right: Spy("x" * 100000))
        with _num_proxies(1):
            ident = throttle_ident(_request("ignored"))
        assert ident == "xff:" + "x" * 64
        # The only slice taken of the entry is the cut, before the filter.
        assert seen == [ip_address._MAX_RAW_ENTRY_LENGTH]

    def test_whitespace_padding_counts_towards_the_cut(self):
        entry = " " * ip_address._MAX_RAW_ENTRY_LENGTH + "client-one"
        with _num_proxies(1):
            assert throttle_ident(_request(f"{SPOOF},{entry}")) == "xff:"

    @pytest.mark.parametrize("num_proxies", [None, 1])
    def test_only_the_rightmost_part_of_a_long_header_is_read(self, monkeypatch, num_proxies):
        lengths = []
        real = ip_address._forwarded_entry

        def spy(forwarded_for, from_right):
            lengths.append(len(forwarded_for))
            return real(forwarded_for, from_right)

        monkeypatch.setattr(ip_address, "_forwarded_entry", spy)
        header = "x" * 200000 + f", {CLIENT}"
        with _num_proxies(num_proxies):
            request = _request(header)
            assert get_client_ip(request) == CLIENT
            ident = throttle_ident(request)
        assert lengths and max(lengths) == ip_address._MAX_FORWARDED_HEADER_LENGTH
        if num_proxies is None:
            # DRF's whole-header key, from the part of the header that is read.
            assert ident.endswith(f",{CLIENT}")
            assert len(ident) <= ip_address._MAX_FORWARDED_HEADER_LENGTH
        else:
            assert ident == CLIENT

    def test_the_readable_part_holds_eleven_entries_at_their_longest(self):
        padded = " " * (ip_address._MAX_RAW_ENTRY_LENGTH - len(CLIENT)) + CLIENT
        header = ",".join(["x" * 1000] + [padded] * 11)
        with _num_proxies(10):
            assert get_client_ip(_request(header)) == CLIENT


class TestBlankHeader:
    """A header that is present but blank keys a throttle on ``xff:``, never on the peer."""

    @pytest.mark.parametrize(
        "header",
        ["", " ", "\t \t", "a," + " " * ip_address._MAX_FORWARDED_HEADER_LENGTH, "\u00a0"],
    )
    @pytest.mark.parametrize("num_proxies", [None, 1, 2])
    def test_a_blank_readable_part_keys_on_a_fixed_token(self, header, num_proxies):
        with _num_proxies(num_proxies):
            request = _request(header)
            assert throttle_ident(request) == "xff:"
            assert throttle_ident(request) != PEER
            # The recorded address still falls back to the peer.
            assert get_client_ip(request) == PEER

    def test_num_proxies_zero_still_ignores_the_header(self):
        with _num_proxies(0):
            assert throttle_ident(_request(" ")) == PEER

    def test_without_the_header_the_peer_is_used(self):
        for num_proxies in (None, 1):
            with _num_proxies(num_proxies):
                assert throttle_ident(_request()) == PEER


class TestIpv6Prefix:
    """Per-address budgets key IPv6 on its prefix; recorded addresses do not."""

    def test_two_addresses_in_one_64_share_a_bucket(self):
        with _num_proxies(1):
            first = throttle_ident(_request(f"{SPOOF}, 2001:db8:1:2::1"))
            second = throttle_ident(_request(f"{SPOOF}, 2001:db8:1:2:ffff:ffff:ffff:fffe"))
        assert first == second == "2001:db8:1:2::/64"

    def test_addresses_in_different_64s_get_separate_buckets(self):
        with _num_proxies(1):
            first = throttle_ident(_request(f"{SPOOF}, 2001:db8:1:2::1"))
            second = throttle_ident(_request(f"{SPOOF}, 2001:db8:1:3::1"))
        assert first != second
        assert {first, second} == {"2001:db8:1:2::/64", "2001:db8:1:3::/64"}

    def test_ipv4_is_keyed_per_address(self):
        with _num_proxies(1):
            first = throttle_ident(_request(f"{SPOOF}, 203.0.113.7"))
            second = throttle_ident(_request(f"{SPOOF}, 203.0.113.8"))
        assert (first, second) == ("203.0.113.7", "203.0.113.8")

    @pytest.mark.parametrize("entry", ["::ffff:203.0.113.7", "[::ffff:203.0.113.7]:443", "::FFFF:cb00:7107"])
    def test_ipv4_mapped_addresses_are_ipv4(self, entry):
        with _num_proxies(1):
            assert throttle_ident(_request(f"{SPOOF}, {entry}")) == "203.0.113.7"
            assert throttle_ident(_request(f"{SPOOF}, ::ffff:203.0.113.8")) == "203.0.113.8"

    @pytest.mark.parametrize("entry", ["unknown", "2001:db8::zz", "[2001:db8::1]:0"])
    def test_the_xff_key_is_unchanged(self, entry):
        with _num_proxies(1):
            assert throttle_ident(_request(f"{SPOOF}, {entry}")) == f"xff:{entry}"

    def test_zone_ids_are_dropped_before_the_prefix(self):
        with _num_proxies(1):
            first = throttle_ident(_request(f"{SPOOF}, fe80::1%eth0"))
            second = throttle_ident(_request(f"{SPOOF}, [fe80::2%25eth1]:443"))
        assert first == second == "fe80::/64"

    @pytest.mark.parametrize("num_proxies", [0, None])
    def test_the_peer_is_keyed_on_its_prefix_too(self, num_proxies):
        with _num_proxies(num_proxies):
            assert throttle_ident(_request(remote_addr="2001:db8:1:2::5")) == "2001:db8:1:2::/64"
            assert throttle_ident(_request(remote_addr=PEER)) == PEER

    def test_the_whole_header_key_is_unchanged_when_num_proxies_is_unset(self):
        with _num_proxies(None):
            assert throttle_ident(_request("2001:db8:1:2::1")) == "2001:db8:1:2::1"

    def test_recorded_addresses_keep_the_full_address(self):
        with _num_proxies(1):
            assert get_client_ip(_request(f"{SPOOF}, 2001:db8:1:2::1")) == "2001:db8:1:2::1"
        with _num_proxies(0):
            assert get_client_ip(_request(remote_addr="2001:db8:1:2::5")) == "2001:db8:1:2::5"

    @pytest.mark.parametrize(
        "prefix, key",
        [(48, "2001:db8:1::/48"), (56, "2001:db8:1:200::/56"), (128, "2001:db8:1:2ff::1/128")],
    )
    def test_the_prefix_follows_the_setting(self, prefix, key):
        with _num_proxies(1), override_settings(THROTTLE_IPV6_PREFIX=prefix):
            assert throttle_ident(_request(f"{SPOOF}, 2001:db8:1:2ff::1")) == key
            assert throttle_ident(_request(f"{SPOOF}, 203.0.113.7")) == "203.0.113.7"

    @pytest.mark.parametrize("value", [None, 0, 32, 47, 129, "64", True, 64.0])
    def test_a_prefix_set_outside_the_settings_check_counts_as_64(self, value):
        with _num_proxies(1), override_settings(THROTTLE_IPV6_PREFIX=value):
            assert throttle_ident(_request(f"{SPOOF}, 2001:db8:1:2::1")) == "2001:db8:1:2::/64"

    def test_teredo_addresses_are_keyed_on_all_128_bits(self):
        # 2001::/32: the upper 64 bits name the Teredo server, which every
        # client of that server shares.
        first = "2001:0:4136:e378:8000:63bf:3fff:fdd2"
        second = "2001:0:4136:e378:8000:63bf:3fff:fdd3"
        with _num_proxies(1):
            first_key = throttle_ident(_request(f"{SPOOF}, {first}"))
            second_key = throttle_ident(_request(f"{SPOOF}, [{second}]:443"))
        assert first_key == "2001:0:4136:e378:8000:63bf:3fff:fdd2/128"
        assert second_key == "2001:0:4136:e378:8000:63bf:3fff:fdd3/128"
        with _num_proxies(1), override_settings(THROTTLE_IPV6_PREFIX=48):
            assert throttle_ident(_request(f"{SPOOF}, {first}")) == first_key
        # Next to 2001::/32, the prefix applies as usual.
        with _num_proxies(1):
            assert throttle_ident(_request(f"{SPOOF}, 2001:1::1")) == "2001:1::/64"

    @pytest.mark.parametrize("value", ["", "garbage", None, 7, "x" * 10000])
    def test_budget_address_key_of_a_non_address_is_empty(self, value):
        assert budget_address_key(value) == ""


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
    @pytest.mark.parametrize("num_proxies", [None, 0, 1, 2])
    def test_the_audit_row_keeps_the_peer_no_header_can_change(self, num_proxies):
        with _num_proxies(num_proxies):
            context = audit_context_from_request(_request(f"{SPOOF}, {SPOOF}, {CLIENT}"))
        assert context.source_ip == PEER

    def test_the_derived_address_is_logged_with_the_request_id(self, caplog):
        with _num_proxies(1), caplog.at_level("INFO", logger="plane.api"):
            context = audit_context_from_request(_request(f"{SPOOF}, {CLIENT}"))
        record = next(r for r in caplog.records if r.getMessage() == "runner audit request")
        assert record.request_id == context.request_id
        assert record.client_ip == CLIENT
        assert record.source_ip == PEER

    def test_no_valid_address_records_none(self):
        with _num_proxies(0):
            context = audit_context_from_request(_request(remote_addr="not-an-ip"))
        assert context.source_ip is None


class TestCspReportCap:
    @pytest.fixture(autouse=True)
    def _pinned_clock(self, monkeypatch):
        # The cap counts per clock minute. Pinned mid-minute, so a run that
        # straddles a minute boundary on the real clock cannot split the
        # reports across two budgets.
        # The budgets live in the cache, so each test starts from empty ones.
        from types import SimpleNamespace

        from django.core.cache import cache

        from plane.web import views

        monkeypatch.setattr(views, "time", SimpleNamespace(time=lambda: 1_800_000_030.0))
        cache.clear()
        yield
        cache.clear()

    def test_the_cap_is_per_client_not_per_proxy(self, caplog):
        from plane.web import views

        first, second = (f"198.18.{secrets.randbelow(256)}.{index}" for index in (1, 2))

        def report(address):
            request = RequestFactory().post(
                "/api/csp-report/",
                '{"csp-report": {"effective-directive": "img-src"}}',
                content_type="application/csp-report",
                HTTP_X_FORWARDED_FOR=address,
            )
            request.META["REMOTE_ADDR"] = PEER
            views.csp_report(request)

        with _num_proxies(1), caplog.at_level("WARNING", logger="plane.security.csp"):
            for _ in range(views.CSP_REPORT_PER_MINUTE + 5):
                report(first)
            # Another client behind the same proxy still has its own budget.
            report(second)
        logged = [record for record in caplog.records if record.name == "plane.security.csp"]
        assert len(logged) == views.CSP_REPORT_PER_MINUTE + 1

    def test_the_cap_is_per_ipv6_prefix(self, caplog):
        from plane.web import views

        network = f"2001:db8:{secrets.randbelow(65536):x}:{secrets.randbelow(65536):x}"
        other = f"2001:db8:{secrets.randbelow(65536):x}:{secrets.randbelow(65536):x}"
        while other == network:
            other = f"2001:db8:{secrets.randbelow(65536):x}:{secrets.randbelow(65536):x}"

        def report(address):
            request = RequestFactory().post(
                "/api/csp-report/",
                '{"csp-report": {"effective-directive": "img-src"}}',
                content_type="application/csp-report",
                HTTP_X_FORWARDED_FOR=address,
            )
            request.META["REMOTE_ADDR"] = PEER
            views.csp_report(request)

        with _num_proxies(1), caplog.at_level("WARNING", logger="plane.security.csp"):
            # A new address in the same /64 for every report shares one cap.
            for index in range(views.CSP_REPORT_PER_MINUTE + 5):
                report(f"{network}::{index + 1:x}")
            # Another /64 has its own.
            report(f"{other}::1")
        logged = [record for record in caplog.records if record.name == "plane.security.csp"]
        assert len(logged) == views.CSP_REPORT_PER_MINUTE + 1
