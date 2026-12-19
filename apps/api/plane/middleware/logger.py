# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import hashlib
import hmac
import logging
import time

# Django imports
from django.conf import settings
from django.http import HttpRequest

# Third party imports
from rest_framework.request import Request

# Module imports
from plane.utils.ip_address import get_client_ip
from plane.utils.exception_logger import log_exception
from plane.bgtasks.logger_task import process_logs
from plane.utils.log_redaction import REDACTED, redact_body, redact_headers, redact_path, redact_query_string

api_logger = logging.getLogger("plane.api.request")
exception_logger = logging.getLogger("plane.exception")


def _redacted(field, redact, *args):
    """Run one redaction; if it fails, store the marker so the row is still written.

    Only the field and the exception type are logged: the message of an error
    raised on request data could quote that data.
    """
    try:
        return redact(*args)
    except Exception as e:
        exception_logger.warning("Redaction of %s failed: %s", field, type(e).__name__)
        return REDACTED


def _logged_path(request):
    resolver_match = getattr(request, "resolver_match", None)
    return _redacted("path", redact_path, request.path, getattr(resolver_match, "kwargs", None))


class RequestLoggerMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def _should_log_route(self, request: Request | HttpRequest) -> bool:
        """
        Determines whether a route should be logged based on the request and status code.
        """
        # Don't log health checks
        if request.path == "/" and request.method == "GET":
            return False
        return True

    def __call__(self, request):
        # get the start time
        start_time = time.time()

        # Get the response
        response = self.get_response(request)

        # calculate the duration
        duration = time.time() - start_time

        # Check if logging is required
        log_true = self._should_log_route(request=request)

        # If logging is not required, return the response
        if not log_true:
            return response

        user_id = (
            request.user.id if getattr(request, "user") and getattr(request.user, "is_authenticated", False) else None
        )

        user_agent = request.META.get("HTTP_USER_AGENT", "")

        # The path only: the query string can carry tokens, invitation and
        # sign-in codes or search text, and a path segment captured as a
        # credential URL argument (a password-reset token) is replaced.
        path = _logged_path(request)

        # Log the request information
        api_logger.info(
            f"{request.method} {path} {response.status_code}",
            extra={
                "path": path,
                "method": request.method,
                "status_code": response.status_code,
                "duration_ms": int(duration * 1000),
                "remote_addr": get_client_ip(request),
                "user_agent": user_agent,
                "user_id": user_id,
            },
        )

        # return the response
        return response


def _authenticated_by_api_key(request):
    """Whether APIKeyAuthentication accepted this request's key."""
    return getattr(request, "api_key_authenticated", False) is True


class APITokenLogMiddleware:
    """
    Middleware to log External API requests to PostgreSQL.
    """

    API_KEY_HEADER = "X-Api-Key"
    # Column sizes of APIActivityLog; a longer value would fail the insert.
    MAX_PATH_LENGTH = 255
    MAX_USER_AGENT_LENGTH = 512

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Read (and cache) the body before the view consumes the stream, but
        # only for the requests that are logged. RequestBodySizeLimitMiddleware
        # has already read it, so this is the cached copy.
        request_body = request.body if request.headers.get(self.API_KEY_HEADER) else None
        response = self.get_response(request)
        self.process_request(request, response, request_body)
        return response

    def process_request(self, request, response, request_body):
        api_key = request.headers.get(self.API_KEY_HEADER)

        # Only a request whose key APIKeyAuthentication accepted is logged; a
        # header alone, valid or not, writes no row.
        if not api_key or not _authenticated_by_api_key(request):
            return

        user_agent = request.META.get("HTTP_USER_AGENT")

        try:
            log_data = {
                # Tokenize the (high-entropy) API key into a stable, non-reversible
                # identifier so logs can be correlated to a token without ever
                # persisting the raw key. A keyed HMAC is used rather than a bare
                # hash so the digest cannot be precomputed from a known key value.
                "token_identifier": hmac.new(
                    settings.SECRET_KEY.encode(), api_key.encode(), hashlib.sha256
                ).hexdigest(),
                "path": _logged_path(request)[: self.MAX_PATH_LENGTH],
                "method": request.method,
                # Credential values are redacted in the query, the headers and
                # a JSON body; any other body is stored as its size only.
                "query_params": _redacted("query_params", redact_query_string, request.META.get("QUERY_STRING", "")),
                "headers": _redacted("headers", lambda headers: str(redact_headers(headers)), request.headers),
                "body": _redacted("body", redact_body, request_body),
                # The response is not stored: it copies workspace data, and
                # can hold a newly issued token, into a table kept for the
                # whole retention period.
                "response_body": None,
                "response_code": response.status_code,
                "ip_address": get_client_ip(request=request),
                "user_agent": user_agent[: self.MAX_USER_AGENT_LENGTH] if user_agent else None,
            }

            process_logs.delay(log_data=log_data)

        except Exception as e:
            log_exception(e)

        return None
