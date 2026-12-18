# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
Unit tests for APITokenLogMiddleware and RequestLoggerMiddleware.

Covers the credential-hygiene guarantees of the request loggers:
- the raw API key is never persisted (a non-reversible hash is stored instead)
- sensitive request headers are redacted before being logged
- the request log line carries the path without its query string
- the activity log row stores a redacted query, headers and JSON body, a size
  marker for any other body, and no response body
"""

import ast
import hashlib
import hmac
import json
import logging
import uuid
from unittest.mock import Mock, patch

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse, JsonResponse
from django.test import Client, RequestFactory
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from plane.bgtasks.logger_task import log_to_postgres
from plane.db.models import APIActivityLog
from plane.middleware.logger import APITokenLogMiddleware, RequestLoggerMiddleware


@pytest.fixture
def request_factory():
    return RequestFactory()


@pytest.fixture
def middleware():
    return APITokenLogMiddleware(Mock(return_value=HttpResponse(b"{}")))


@pytest.mark.unit
class TestAPITokenLogMiddleware:
    API_KEY = "plane_api_supersecretvalue"
    AUTHORIZATION = "Bearer secret-bearer-token"
    COOKIE = "sessionid=secret-session-value"

    def _captured_log_data(self, middleware, request_factory):
        request = request_factory.get(
            "/api/v1/workspaces/",
            HTTP_X_API_KEY=self.API_KEY,
            HTTP_AUTHORIZATION=self.AUTHORIZATION,
            HTTP_COOKIE=self.COOKIE,
        )
        request.user = AnonymousUser()
        request.api_key_authenticated = True
        response = HttpResponse(b"{}")
        with patch("plane.middleware.logger.process_logs") as process_logs:
            middleware.process_request(request, response, request_body=b"")
            assert process_logs.delay.called
            return process_logs.delay.call_args.kwargs["log_data"]

    def test_token_identifier_is_hashed_not_plaintext(self, middleware, request_factory):
        log_data = self._captured_log_data(middleware, request_factory)

        expected_hash = hmac.new(settings.SECRET_KEY.encode(), self.API_KEY.encode(), hashlib.sha256).hexdigest()
        assert log_data["token_identifier"] == expected_hash
        assert self.API_KEY not in log_data["token_identifier"]

    def test_sensitive_headers_are_redacted(self, middleware, request_factory):
        log_data = self._captured_log_data(middleware, request_factory)

        # None of the sensitive header values may appear in the logged headers.
        assert self.API_KEY not in log_data["headers"]
        assert self.AUTHORIZATION not in log_data["headers"]
        assert self.COOKIE not in log_data["headers"]
        assert "[REDACTED]" in log_data["headers"]

    def test_no_log_without_api_key(self, middleware, request_factory):
        request = request_factory.get("/api/v1/workspaces/")
        request.user = AnonymousUser()
        with patch("plane.middleware.logger.process_logs") as process_logs:
            middleware.process_request(request, HttpResponse(b"{}"), request_body=b"")
            assert not process_logs.delay.called

    def test_no_log_for_a_key_that_did_not_authenticate(self, middleware, request_factory):
        request = request_factory.get("/api/v1/workspaces/", HTTP_X_API_KEY=self.API_KEY)
        request.user = AnonymousUser()
        with patch("plane.middleware.logger.process_logs") as process_logs:
            middleware.process_request(request, HttpResponse(b"{}"), request_body=b"")
            assert not process_logs.delay.called


SECRET_VALUES = (
    "cookie-session-secret",
    "bearer-secret-value",
    "csrf-secret-value",
    "proxy-secret-value",
    "plane_api_middleware_secret",
    "query-token-secret",
    "body-password-secret",
    "nested-token-secret",
    "response-token-secret",
)


class _RecordCollector(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def request_log_records():
    logger = logging.getLogger("plane.api.request")
    collector = _RecordCollector()
    previous_level, previous_disabled = logger.level, logger.disabled
    logger.addHandler(collector)
    logger.setLevel(logging.INFO)
    logger.disabled = False
    try:
        yield collector.records
    finally:
        logger.removeHandler(collector)
        logger.setLevel(previous_level)
        logger.disabled = previous_disabled


def _view(request):
    # A response that would hand out a credential if it were persisted.
    return JsonResponse({"name": "Ada", "api_token": "response-token-secret"}, status=201)


def _middleware_stack():
    """Both logging middlewares in their settings order around a view."""
    return APITokenLogMiddleware(RequestLoggerMiddleware(_view))


def _request_with_headers(request_factory, body, content_type="application/json"):
    request = request_factory.post(
        "/api/v1/workspaces/acme/projects/?token=query-token-secret&search=hello",
        data=body,
        content_type=content_type,
        HTTP_COOKIE="session-id=cookie-session-secret; csrftoken=csrf-secret-value",
        HTTP_AUTHORIZATION="Bearer bearer-secret-value",
        HTTP_X_CSRFTOKEN="csrf-secret-value",
        HTTP_PROXY_AUTHORIZATION="Basic proxy-secret-value",
        HTTP_X_API_KEY="plane_api_middleware_secret",
    )
    request.user = AnonymousUser()
    request.api_key_authenticated = True
    return request


def _run_and_persist(request):
    """Run the stack and persist the activity row synchronously, as the worker would."""
    with patch("plane.middleware.logger.process_logs") as task:
        task.delay.side_effect = lambda log_data: log_to_postgres(log_data)
        response = _middleware_stack()(request)
        assert task.delay.call_count == 1
    return response, APIActivityLog.objects.get()


JSON_BODY = json.dumps(
    {
        "name": "Roadmap",
        "password": "body-password-secret",
        "settings": {"integration": {"access_token": "nested-token-secret", "label": "keep-me"}},
    }
)


@pytest.mark.unit
@pytest.mark.django_db
class TestRequestLoggingRedaction:
    def test_request_log_has_no_query_or_secret(self, request_factory, request_log_records):
        response, _row = _run_and_persist(_request_with_headers(request_factory, JSON_BODY))
        assert response.status_code == 201

        assert len(request_log_records) == 1
        record = request_log_records[0]
        assert record.getMessage() == "POST /api/v1/workspaces/acme/projects/ 201"
        assert record.path == "/api/v1/workspaces/acme/projects/"
        rendered = json.dumps({key: str(value) for key, value in vars(record).items()})
        assert "?" not in record.getMessage()
        assert "search=hello" not in rendered
        for secret in SECRET_VALUES:
            assert secret not in rendered

    def test_activity_row_is_redacted(self, request_factory, request_log_records):
        _response, row = _run_and_persist(_request_with_headers(request_factory, JSON_BODY))

        assert row.path == "/api/v1/workspaces/acme/projects/"
        assert row.query_params == "token=[REDACTED]&search=hello"

        headers = ast.literal_eval(row.headers)
        for name in ("Cookie", "Authorization", "X-Csrftoken", "Proxy-Authorization", "X-Api-Key"):
            assert headers[name] == "[REDACTED]"
        assert headers["Content-Type"] == "application/json"

        assert json.loads(row.body) == {
            "name": "Roadmap",
            "password": "[REDACTED]",
            "settings": {"integration": {"access_token": "[REDACTED]", "label": "keep-me"}},
        }
        assert row.response_body is None
        assert row.response_code == 201

        stored = " ".join(str(getattr(row, field.attname)) for field in APIActivityLog._meta.concrete_fields)
        for secret in SECRET_VALUES:
            assert secret not in stored

    def test_form_body_is_stored_as_size_only(self, request_factory, request_log_records):
        body = "password=body-password-secret&name=Roadmap"
        _response, row = _run_and_persist(
            _request_with_headers(request_factory, body, content_type="application/x-www-form-urlencoded")
        )
        assert row.body == f"[Non-JSON body, {len(body)} bytes]"

    def test_binary_body_is_stored_as_size_only(self, request_factory, request_log_records):
        body = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
        _response, row = _run_and_persist(
            _request_with_headers(request_factory, body, content_type="application/octet-stream")
        )
        assert row.body == f"[Non-JSON body, {len(body)} bytes]"

    def test_credential_path_segment_is_redacted(self, request_factory, request_log_records):
        request = _request_with_headers(request_factory, JSON_BODY)
        request.path = "/auth/reset-password/MQ/reset-token-secret/"
        request.resolver_match = Mock(kwargs={"uidb64": "MQ", "token": "reset-token-secret"})

        _response, row = _run_and_persist(request)

        assert row.path == "/auth/reset-password/MQ/[REDACTED]/"
        assert request_log_records[0].getMessage() == "POST /auth/reset-password/MQ/[REDACTED]/ 201"

    def test_long_path_and_user_agent_fit_their_columns(self, request_factory, request_log_records):
        request = _request_with_headers(request_factory, JSON_BODY)
        request.path = "/api/v1/" + "a" * 400 + "/"
        request.META["HTTP_USER_AGENT"] = "agent/" + "b" * 900

        _response, row = _run_and_persist(request)

        assert row.path == request.path[:255]
        assert row.user_agent == request.META["HTTP_USER_AGENT"][:512]


RESET_SECRET = "client-reset-token-value"


@pytest.mark.unit
@pytest.mark.django_db
class TestResetPathThroughURLConf:
    """Requests through the real URLconf and middleware stack, not a mocked resolver.

    These routes take no API key, so no row would be written; the key is treated
    as authenticated here so that the stored path is still checked.
    """

    def _send(self, path):
        client = Client(raise_request_exception=False)
        with (
            patch("plane.middleware.logger.process_logs") as task,
            patch("plane.middleware.logger._authenticated_by_api_key", return_value=True),
        ):
            response = client.post(path, data={}, HTTP_X_API_KEY="plane_api_urlconf_probe")
            assert task.delay.call_count == 1
            return response, task.delay.call_args.kwargs["log_data"]

    def test_resolved_reset_path(self, request_log_records):
        uidb64 = urlsafe_base64_encode(force_bytes(str(uuid.uuid4())))
        response, log_data = self._send(f"/auth/reset-password/{uidb64}/{RESET_SECRET}/")

        assert response.wsgi_request.resolver_match.kwargs == {"uidb64": uidb64, "token": RESET_SECRET}
        assert log_data["path"] == f"/auth/reset-password/{uidb64}/[REDACTED]/"
        messages = [record.getMessage() for record in request_log_records]
        assert messages == [f"POST /auth/reset-password/{uidb64}/[REDACTED]/ {response.status_code}"]
        assert all(RESET_SECRET not in str(vars(record)) for record in request_log_records)

    @pytest.mark.parametrize(
        "path",
        [
            f"/auth/reset-password/MQ/{RESET_SECRET}",
            f"/auth/reset-password/MQ/{RESET_SECRET}/extra/",
            f"/auth/spaces/reset-password/MQ/{RESET_SECRET}/extra/",
        ],
    )
    def test_unresolved_reset_path(self, request_log_records, path):
        response, log_data = self._send(path)

        assert response.wsgi_request.resolver_match is None
        prefix = path.split("MQ/")[0]
        assert log_data["path"] == f"{prefix}[REDACTED]"
        # CommonMiddleware, outside the logger, may turn the 404 into a slash redirect.
        assert [record.getMessage() for record in request_log_records] == [f"POST {prefix}[REDACTED] 404"]
        assert all(RESET_SECRET not in str(vars(record)) for record in request_log_records)


@pytest.mark.unit
@pytest.mark.django_db
class TestActivityRowSurvivesHostileInput:
    def test_deep_nesting_in_query_and_referer_still_writes_a_row(self, request_factory, request_log_records):
        nested = "%2Fx%3Fnext%3D" * 5000
        request = request_factory.get(
            f"/api/v1/workspaces/acme/?next={nested}&token=query-token-secret",
            HTTP_X_API_KEY="plane_api_middleware_secret",
            HTTP_REFERER="https://app.test/?" + "next=/x?" * 5000 + "token=referer-secret",
        )
        request.user = AnonymousUser()
        request.api_key_authenticated = True

        _response, row = _run_and_persist(request)

        assert row.query_params == f"next=[URL, {len(nested)} characters]&token=[REDACTED]"
        assert "referer-secret" not in row.headers

    def test_a_failing_redaction_stores_the_marker(self, request_factory, request_log_records):
        request = _request_with_headers(request_factory, JSON_BODY)
        exception_logger = logging.getLogger("plane.exception")
        collector = _RecordCollector()
        exception_logger.addHandler(collector)
        try:
            with patch(
                "plane.middleware.logger.redact_query_string",
                side_effect=RecursionError("token=query-token-secret"),
            ):
                _response, row = _run_and_persist(request)
        finally:
            exception_logger.removeHandler(collector)

        assert row.query_params == "[REDACTED]"
        assert json.loads(row.body)["password"] == "[REDACTED]"
        # Only the field and the exception type are logged, never the message.
        assert [record.getMessage() for record in collector.records] == [
            "Redaction of query_params failed: RecursionError"
        ]
        assert all(record.exc_info is None for record in collector.records)
