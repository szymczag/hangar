# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The API's own Content-Security-Policy and the endpoint that collects the
frontends' violation reports."""

import json
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from plane.web import views

REPORT_URL = "/api/csp-report/"


def report(**fields):
    return json.dumps({"csp-report": {"document-uri": "https://hangar.example/", **fields}})


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


# The middle of a clock minute. The report cap counts per clock minute, so a
# burst that happened to straddle a minute boundary on the real clock landed in
# two buckets and logged more than one minute's worth.
PINNED_NOW = 1_800_000_030.0


@pytest.fixture
def pinned_clock(monkeypatch):
    now = {"value": PINNED_NOW}
    monkeypatch.setattr(views, "time", SimpleNamespace(time=lambda: now["value"]))
    return now


@pytest.mark.contract
@pytest.mark.django_db
class TestApiContentSecurityPolicy:
    def test_api_responses_allow_nothing(self):
        response = APIClient().get("/api/instances/")
        assert response["Content-Security-Policy"].startswith("default-src 'none'")
        assert "frame-ancestors 'none'" in response["Content-Security-Policy"]


@pytest.mark.contract
@pytest.mark.django_db
class TestCspReportEndpoint:
    def test_accepts_a_report_without_authentication_or_csrf(self, caplog):
        client = APIClient(enforce_csrf_checks=True)
        with caplog.at_level("WARNING", logger="plane.security.csp"):
            response = client.post(
                REPORT_URL,
                report(**{"effective-directive": "style-src-attr", "blocked-uri": "inline"}),
                content_type="application/csp-report",
            )

        assert response.status_code == 204
        record = next(r for r in caplog.records if r.name == "plane.security.csp")
        assert record.csp_report["effective-directive"] == "style-src-attr"

    def test_trusted_types_report_keeps_the_sink(self, caplog):
        with caplog.at_level("WARNING", logger="plane.security.csp"):
            APIClient().post(
                REPORT_URL,
                report(
                    **{
                        "effective-directive": "require-trusted-types-for",
                        "blocked-uri": "trusted-types-sink",
                        "disposition": "report",
                        "script-sample": "Element innerHTML|<svg xmlns=",
                        "column-number": 1793,
                    }
                ),
                content_type="application/csp-report",
            )

        record = next(r for r in caplog.records if r.name == "plane.security.csp")
        fields = record.csp_report
        assert fields["script-sample"] == "Element innerHTML|<svg xmlns="
        # Readable whatever the formatter: the fields are in the message itself.
        assert '"script-sample": "Element innerHTML|<svg xmlns="' in record.getMessage()
        assert fields["disposition"] == "report"
        assert fields["column-number"] == "1793"

    def test_only_post(self):
        assert APIClient().get(REPORT_URL).status_code == 405

    def test_rejects_malformed_and_oversized_bodies(self):
        client = APIClient()
        assert client.post(REPORT_URL, "not json", content_type="application/csp-report").status_code == 400
        oversized = report(**{"blocked-uri": "x" * 20000})
        assert client.post(REPORT_URL, oversized, content_type="application/csp-report").status_code == 413

    @pytest.mark.parametrize(
        "body",
        ["[" * 16_000, '{"csp-report":' + "[" * 16_000, "[" * 40 + "]" * 40],
        ids=["unclosed", "inside-a-report", "closed"],
    )
    def test_rejects_deep_nesting_without_parsing_it(self, monkeypatch, caplog, body):
        def fail(*args, **kwargs):
            raise AssertionError("an over-deep report must not be parsed")

        monkeypatch.setattr(views.json, "loads", fail)
        with caplog.at_level("WARNING", logger="plane.security.csp"):
            response = APIClient().post(REPORT_URL, body, content_type="application/csp-report")

        assert response.status_code == 400
        assert not [r for r in caplog.records if r.name == "plane.security.csp"]

    @pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be", "utf-32-le"])
    def test_rejects_deep_nesting_in_any_encoding_the_decoder_reads(self, monkeypatch, caplog, encoding):
        # Checked on the text the decoder would read, not on the raw bytes.
        body = ('{"csp-report": ["\u2200\u2222", ' + "[" * 1_000).encode(encoding)

        def fail(*args, **kwargs):
            raise AssertionError("an over-deep report must not be parsed")

        monkeypatch.setattr(views.json, "loads", fail)
        with caplog.at_level("WARNING", logger="plane.security.csp"):
            response = APIClient().post(REPORT_URL, body, content_type="application/csp-report")

        assert response.status_code == 400
        assert not [r for r in caplog.records if r.name == "plane.security.csp"]

    def test_accepts_a_report_in_a_wide_encoding(self, caplog):
        body = json.dumps({"csp-report": {"violated-directive": "script-src", "blocked-uri": "inline"}})
        with caplog.at_level("WARNING", logger="plane.security.csp"):
            response = APIClient().post(REPORT_URL, body.encode("utf-16"), content_type="application/csp-report")
        assert response.status_code == 204
        assert [r for r in caplog.records if r.name == "plane.security.csp"]

    def test_logging_is_rate_limited_per_client(self, caplog, pinned_clock):
        client = APIClient()
        with caplog.at_level("WARNING", logger="plane.security.csp"):
            for _ in range(40):
                client.post(REPORT_URL, report(), content_type="application/csp-report")

        logged = [r for r in caplog.records if r.name == "plane.security.csp"]
        assert len(logged) == views.CSP_REPORT_PER_MINUTE == 30

    def test_the_budget_is_counted_per_clock_minute(self, caplog, pinned_clock):
        client = APIClient()

        def logged_after(count):
            with caplog.at_level("WARNING", logger="plane.security.csp"):
                for _ in range(count):
                    client.post(REPORT_URL, report(), content_type="application/csp-report")
            return len([r for r in caplog.records if r.name == "plane.security.csp"])

        # The last second of the minute still shares its budget.
        pinned_clock["value"] = PINNED_NOW + 29
        assert logged_after(35) == 30
        # The next minute starts a new one.
        pinned_clock["value"] = PINNED_NOW + 30
        assert logged_after(1) == 31
