# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Outbound fetches read the response body as a stream, stop at a size cap
counted after decompression, and always close the response.

- Work item link crawl: the page is parsed up to 1 MB; the favicon is read up to
  100 KB and stored only when it is a complete ``image/*`` body from a 200
  response, otherwise the default icon is used.
- Webhook delivery: the webhook log keeps at most 10 KB of the response body;
  retry behaviour is unchanged.
- A read is bounded by wall-clock time whatever the server's pacing: a server
  that drips bytes just inside the read timeout is cut off at the deadline, and
  the Celery tasks carry soft and hard time limits for the connect and header
  phases. A crawl that hits its soft limit stores the default title and icon; a
  delivery that hits it is logged and retried like any transport failure.
- Streaming does not bypass the SSRF checks: every redirect hop is still
  validated, and a hop that is not followed is closed.
"""

import base64
import io
import socket
import threading
import time
import tracemalloc
import zlib
from unittest.mock import MagicMock, patch

import pytest
import requests
import urllib3
from celery.exceptions import SoftTimeLimitExceeded
from requests.structures import CaseInsensitiveDict

from plane.bgtasks import webhook_task, work_item_link_task
from plane.bgtasks.webhook_task import (
    MAX_WEBHOOK_RESPONSE_BYTES,
    MAX_WEBHOOK_RESPONSE_SECONDS,
    WEBHOOK_SOFT_TIME_LIMIT,
    WEBHOOK_TIME_LIMIT,
    webhook_send_task,
)
from plane.bgtasks.work_item_link_task import (
    CRAWL_SOFT_TIME_LIMIT,
    CRAWL_TIME_LIMIT,
    MAX_BODY_READ_SECONDS,
    MAX_REDIRECTS,
    crawl_work_item_link_title,
    DEFAULT_FAVICON,
    MAX_FAVICON_BYTES,
    MAX_TITLE_HTML_BYTES,
    crawl_work_item_link_title_and_favicon,
    safe_get,
)
from plane.db.models import Webhook, WebhookLog
from plane.utils.url_security import read_capped_body

PAGE_URL = "https://example.com/page"
DEFAULT_FAVICON_URI = f"data:image/svg+xml;base64,{DEFAULT_FAVICON}"
PAGE_HTML = b'<html><head><title>Docs</title><link rel="icon" href="/icon.png"></head>'


class FakeResponse:
    """A streamed response that records how much of its body was read and
    whether it was closed. ``fail_after`` raises a transport error mid-stream."""

    def __init__(self, body, headers=None, status_code=200, fail_after=None, fail_with=None):
        self.body = body
        self.headers = CaseInsensitiveDict(headers or {})
        self.status_code = status_code
        self.bytes_read = 0
        self.closed = False
        self.fail_after = fail_after
        self.fail_with = fail_with or requests.exceptions.ChunkedEncodingError("connection broken")

    def iter_content(self, chunk_size):
        for start in range(0, len(self.body), chunk_size):
            if self.fail_after is not None and self.bytes_read >= self.fail_after:
                raise self.fail_with
            chunk = self.body[start : start + chunk_size]
            self.bytes_read += len(chunk)
            yield chunk

    @property
    def content(self):
        raise AssertionError("the body must be streamed, not read in full")

    @property
    def text(self):
        raise AssertionError("the body must be streamed, not read in full")

    def close(self):
        self.closed = True


def _gzip(prefix, zeros):
    """A real gzip stream: ``prefix`` followed by ``zeros`` zero bytes, built
    without holding the decompressed body in memory."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, 31)
    parts = [compressor.compress(prefix)]
    block = b"\0" * (1024 * 1024)
    for _ in range(zeros // len(block)):
        parts.append(compressor.compress(block))
    parts.append(compressor.flush())
    return b"".join(parts)


def _real_response(body, headers):
    """A requests.Response backed by a urllib3 response over ``body``, so
    iter_content goes through urllib3's own Content-Encoding decoding."""
    raw = urllib3.HTTPResponse(
        body=io.BytesIO(body),
        headers=headers,
        status=200,
        preload_content=False,
        decode_content=True,
    )
    response = requests.Response()
    response.raw = raw
    response.status_code = 200
    response.headers = CaseInsensitiveDict(headers)
    return response


def _crawl(page, favicon):
    """Crawl PAGE_URL with the page and favicon fetches answered by the given responses."""
    with (
        patch.object(work_item_link_task, "safe_get", side_effect=[(page, PAGE_URL), (favicon, PAGE_URL)]),
        patch.object(work_item_link_task, "validate_url_ip"),
    ):
        return crawl_work_item_link_title_and_favicon(PAGE_URL)


def _favicon(body=b"icon-bytes", content_type="image/png", status_code=200, **kwargs):
    headers = {"content-type": content_type} if content_type is not None else {}
    return FakeResponse(body, headers=headers, status_code=status_code, **kwargs)


@pytest.mark.unit
class TestReadCappedBody:
    def test_small_body_is_returned_in_full(self):
        response = FakeResponse(b"hello")
        assert read_capped_body(response, max_bytes=10, max_seconds=10) == (b"hello", False)
        assert response.closed

    def test_body_over_the_cap_is_cut_at_the_cap(self):
        response = FakeResponse(b"x" * 100_000)
        content, truncated = read_capped_body(response, max_bytes=10_000, max_seconds=10)
        assert truncated is True
        assert content == b"x" * 10_000
        assert response.bytes_read < len(response.body)
        assert response.closed

    def test_stops_reading_once_the_time_limit_passes(self):
        response = FakeResponse(b"x" * 100_000)
        # The clock is read once to set the deadline, then after each chunk.
        with patch("plane.utils.url_security.time.monotonic", side_effect=[0, 5, 11]):
            content, truncated = read_capped_body(response, max_bytes=1_000_000, max_seconds=10)
        assert truncated is True
        assert len(content) == response.bytes_read < len(response.body)
        assert response.closed

    def test_response_is_closed_when_the_stream_fails(self):
        response = FakeResponse(b"x" * 100_000, fail_after=8192)
        with pytest.raises(requests.exceptions.ChunkedEncodingError):
            read_capped_body(response, max_bytes=1_000_000, max_seconds=10)
        assert response.closed

    def test_gzip_bomb_is_capped_after_decompression(self):
        bomb = _gzip(b"", 128 * 1024 * 1024)
        assert len(bomb) < 1024 * 1024
        response = _real_response(bomb, {"content-type": "text/html", "content-encoding": "gzip"})

        tracemalloc.start()
        try:
            content, truncated = read_capped_body(response, max_bytes=MAX_TITLE_HTML_BYTES, max_seconds=10)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        assert truncated is True
        assert content == b"\0" * MAX_TITLE_HTML_BYTES
        # Memory stays near the cap, not near the 128 MB the stream expands to.
        assert peak < 16 * 1024 * 1024
        assert response.raw.closed


@pytest.mark.unit
class TestWorkItemLinkCrawlCaps:
    def test_normal_page_and_favicon_are_used_in_full(self):
        page, favicon = FakeResponse(PAGE_HTML), _favicon()
        result = _crawl(page, favicon)
        assert result["title"] == "Docs"
        assert result["favicon"] == f"data:image/png;base64,{base64.b64encode(b'icon-bytes').decode()}"
        assert page.closed and favicon.closed

    def test_oversized_page_is_read_up_to_the_cap_and_still_yields_the_title(self):
        page = FakeResponse(PAGE_HTML + b" " * (MAX_TITLE_HTML_BYTES * 3))
        result = _crawl(page, _favicon())
        assert result["title"] == "Docs"
        assert page.bytes_read <= MAX_TITLE_HTML_BYTES + 8192
        assert page.closed

    def test_gzip_bomb_page_yields_the_title_and_is_closed(self):
        page = _real_response(
            _gzip(PAGE_HTML, 64 * 1024 * 1024), {"content-type": "text/html", "content-encoding": "gzip"}
        )
        tracemalloc.start()
        try:
            result = _crawl(page, _favicon())
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert result["title"] == "Docs"
        # The page expands to 64 MB; the crawl holds about the 1 MB cap.
        assert peak < 16 * 1024 * 1024
        assert page.raw.closed

    def test_oversized_favicon_falls_back_to_the_default(self):
        favicon = _favicon(b"x" * (MAX_FAVICON_BYTES * 3))
        result = _crawl(FakeResponse(PAGE_HTML), favicon)
        assert result["favicon"] == DEFAULT_FAVICON_URI
        assert result["favicon_url"] is None
        assert favicon.bytes_read <= MAX_FAVICON_BYTES + 8192
        assert favicon.closed

    def test_favicon_exactly_at_the_cap_is_kept(self):
        body = b"x" * MAX_FAVICON_BYTES
        result = _crawl(FakeResponse(PAGE_HTML), _favicon(body))
        assert result["favicon"] == f"data:image/png;base64,{base64.b64encode(body).decode()}"

    def test_gzip_bomb_favicon_falls_back_to_the_default(self):
        favicon = _real_response(
            _gzip(b"", 32 * 1024 * 1024), {"content-type": "image/png", "content-encoding": "gzip"}
        )
        result = _crawl(FakeResponse(PAGE_HTML), favicon)
        assert result["favicon"] == DEFAULT_FAVICON_URI
        assert favicon.raw.closed

    @pytest.mark.parametrize(
        "content_type",
        ["text/html", "application/octet-stream", "text/html; charset=utf-8", "image/", "image/png x"],
    )
    def test_non_image_content_type_falls_back_to_the_default(self, content_type):
        favicon = _favicon(content_type=content_type)
        result = _crawl(FakeResponse(PAGE_HTML), favicon)
        assert result["favicon"] == DEFAULT_FAVICON_URI
        assert favicon.bytes_read == 0
        assert favicon.closed

    @pytest.mark.parametrize(
        ("content_type", "stored"),
        [("Image/SVG+XML; charset=utf-8", "image/svg+xml"), ("image/png;base64,AAAA", "image/png")],
    )
    def test_image_content_type_is_stored_without_parameters(self, content_type, stored):
        result = _crawl(FakeResponse(PAGE_HTML), _favicon(content_type=content_type))
        assert result["favicon"] == f"data:{stored};base64,{base64.b64encode(b'icon-bytes').decode()}"

    @pytest.mark.parametrize("status_code", [204, 206, 404, 500])
    def test_non_200_favicon_falls_back_to_the_default(self, status_code):
        favicon = _favicon(status_code=status_code)
        result = _crawl(FakeResponse(PAGE_HTML), favicon)
        assert result["favicon"] == DEFAULT_FAVICON_URI
        assert favicon.closed

    def test_page_stream_failure_closes_the_response(self):
        page = FakeResponse(PAGE_HTML + b" " * 100_000, fail_after=8192)
        favicon = _favicon()
        with (
            patch.object(work_item_link_task, "safe_get", side_effect=[(page, PAGE_URL), (favicon, PAGE_URL)]),
            patch.object(work_item_link_task, "pinned_fetch", side_effect=requests.ConnectionError("down")),
        ):
            result = crawl_work_item_link_title_and_favicon(PAGE_URL)
        assert result["title"] is None
        assert page.closed

    def test_favicon_stream_failure_closes_the_response_and_falls_back(self):
        favicon = _favicon(b"x" * 50_000, fail_after=8192)
        result = _crawl(FakeResponse(PAGE_HTML), favicon)
        assert result["favicon"] == DEFAULT_FAVICON_URI
        assert favicon.closed


@pytest.mark.unit
class TestStreamingKeepsSsrfChecks:
    @patch("plane.utils.url_security.requests.Session")
    @patch("plane.utils.url_security.resolve_and_validate")
    def test_streamed_redirect_to_a_blocked_address_is_refused_and_the_hop_closed(self, resolve, session_cls):
        resolve.side_effect = [["93.184.216.34"], ValueError("Access to private/internal networks is not allowed")]
        hop = MagicMock(spec=requests.Response)
        hop.status_code = 302
        hop.headers = {"Location": "http://169.254.169.254/latest/meta-data/"}
        hop_close = hop.close  # the streamed hop's close is wrapped to also close the session
        session_cls.return_value.request.return_value = hop

        with pytest.raises(ValueError):
            safe_get(PAGE_URL)

        assert session_cls.return_value.request.call_args.kwargs["stream"] is True
        assert session_cls.return_value.request.call_args.kwargs["allow_redirects"] is False
        hop_close.assert_called()
        session_cls.return_value.close.assert_called()


@pytest.mark.unit
@pytest.mark.django_db
class TestWebhookResponseBodyCap:
    def _deliver(self, workspace, fetch):
        webhook = Webhook.objects.create(workspace=workspace, url="https://example.com/hook")
        with patch.object(webhook_task, "pinned_fetch", **fetch) as pinned:
            webhook_send_task(
                webhook_id=str(webhook.id),
                slug=workspace.slug,
                event="issue",
                event_data={"id": "1"},
                action="POST",
                current_site="https://hangar.example.com",
                activity=None,
            )
        assert pinned.call_args.kwargs["stream"] is True
        return webhook, WebhookLog.objects.get(webhook=webhook.id)

    def test_normal_response_body_is_stored_in_full(self, workspace):
        response = FakeResponse(b'{"ok": true}')
        _, log = self._deliver(workspace, {"return_value": response})
        assert log.response_status == "200"
        assert log.response_body == '{"ok": true}'
        assert response.closed

    def test_oversized_response_body_is_truncated(self, workspace):
        response = FakeResponse(b"x" * (MAX_WEBHOOK_RESPONSE_BYTES * 10))
        _, log = self._deliver(workspace, {"return_value": response})
        assert log.response_status == "200"
        assert log.response_body == "x" * MAX_WEBHOOK_RESPONSE_BYTES + "... [truncated]"
        assert response.bytes_read <= MAX_WEBHOOK_RESPONSE_BYTES + 8192
        assert response.closed

    def test_invalid_utf8_is_replaced_not_raised(self, workspace):
        _, log = self._deliver(workspace, {"return_value": FakeResponse(b"ok \xff\xfe")})
        assert log.response_body == "ok ��"

    def test_stream_failure_is_retried_as_before_and_closes_the_response(self, workspace):
        response = FakeResponse(b"x" * 100_000, fail_after=8192)
        with pytest.raises(requests.RequestException):
            self._deliver(workspace, {"return_value": response})
        assert response.closed
        log = WebhookLog.objects.get()
        assert log.response_status == "500"
        assert Webhook.objects.get().is_active is True

    def test_transport_error_is_still_retried(self, workspace):
        with pytest.raises(requests.RequestException):
            self._deliver(workspace, {"side_effect": requests.ConnectionError("down")})
        assert WebhookLog.objects.get().response_status == "500"

    def test_rejected_url_is_still_not_retried(self, workspace):
        _, log = self._deliver(workspace, {"side_effect": ValueError("blocked")})
        assert log.response_status == "400"


# Response bodies a slow-drip server sends one byte at a time after its headers.
_DRIP_BODIES = {
    "content-length": (b"Content-Length: 10000000\r\n", b"x"),
    "chunked": (b"Transfer-Encoding: chunked\r\n", b"1\r\nx\r\n"),
    # A gzip header followed by empty stored deflate blocks: the stream never
    # decodes to a byte, so a reader waiting for decoded output never returns.
    "gzip-no-output": (
        b"Content-Encoding: gzip\r\nContent-Length: 10000000\r\n",
        b"\x00\x00\x00\xff\xff",
    ),
}
_GZIP_HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"


class SlowDripServer:
    """A real HTTP server on loopback that sends its headers at once and then the
    body one byte every ``interval`` seconds, always inside the client's read
    timeout, until the client goes away."""

    def __init__(self, kind, interval=0.02):
        self.headers, self.unit = _DRIP_BODIES[kind]
        self.prefix = _GZIP_HEADER if kind == "gzip-no-output" else b""
        self.interval = interval
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.listener.getsockname()[1]}/"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stopped.set()
        self.listener.close()
        self.thread.join(timeout=5)

    def _serve(self):
        try:
            conn, _ = self.listener.accept()
        except OSError:
            return
        with conn:
            conn.recv(65536)
            try:
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n" + self.headers + b"\r\n")
                for byte in self.prefix:
                    conn.sendall(bytes([byte]))
                while not self.stopped.is_set():
                    for byte in self.unit:
                        conn.sendall(bytes([byte]))
                        time.sleep(self.interval)
            except OSError:
                return


def _read_in_thread(url, max_seconds, wait):
    """Read ``url`` through read_capped_body in a thread; return (result, elapsed),
    or (None, None) if it is still reading after ``wait`` seconds."""
    outcome = {}

    def run():
        response = requests.get(url, stream=True, timeout=1)
        start = time.monotonic()
        outcome["result"] = read_capped_body(response, max_bytes=MAX_TITLE_HTML_BYTES, max_seconds=max_seconds)
        outcome["elapsed"] = time.monotonic() - start

    reader = threading.Thread(target=run, daemon=True)
    reader.start()
    reader.join(timeout=wait)
    if reader.is_alive():
        return None, None
    return outcome["result"], outcome["elapsed"]


@pytest.mark.unit
class TestWallClockBound:
    @pytest.mark.parametrize("kind", sorted(_DRIP_BODIES))
    def test_slow_drip_body_is_cut_off_at_the_deadline(self, kind):
        with SlowDripServer(kind) as server:
            result, elapsed = _read_in_thread(server.url, max_seconds=0.5, wait=5)
        assert result is not None, "the read outlived its deadline"
        content, truncated = result
        assert truncated is True
        assert len(content) <= MAX_TITLE_HTML_BYTES
        assert elapsed < 2

    def test_task_time_limits_cover_the_read_limits(self):
        # The crawl reads two bodies (page and favicon) over up to
        # MAX_REDIRECTS + 1 hops each; a delivery reads one body after a
        # connect and first-byte wait of the request timeout (30 s).
        assert crawl_work_item_link_title.soft_time_limit == CRAWL_SOFT_TIME_LIMIT
        assert crawl_work_item_link_title.time_limit == CRAWL_TIME_LIMIT
        assert CRAWL_SOFT_TIME_LIMIT >= 2 * MAX_BODY_READ_SECONDS + 2 * (MAX_REDIRECTS + 1)
        assert CRAWL_TIME_LIMIT > CRAWL_SOFT_TIME_LIMIT

        assert webhook_send_task.soft_time_limit == WEBHOOK_SOFT_TIME_LIMIT
        assert webhook_send_task.time_limit == WEBHOOK_TIME_LIMIT
        assert WEBHOOK_SOFT_TIME_LIMIT >= 30 + 30 + MAX_WEBHOOK_RESPONSE_SECONDS
        assert WEBHOOK_TIME_LIMIT > WEBHOOK_SOFT_TIME_LIMIT

    def test_crawl_soft_limit_on_the_page_stores_the_defaults(self):
        page = FakeResponse(PAGE_HTML + b" " * 100_000, fail_after=8192, fail_with=SoftTimeLimitExceeded())
        result = _crawl(page, _favicon())
        assert result == {"title": None, "favicon": DEFAULT_FAVICON_URI, "url": PAGE_URL, "favicon_url": None}
        assert page.closed

    def test_crawl_soft_limit_on_the_favicon_stores_the_defaults(self):
        favicon = _favicon(b"x" * 50_000, fail_after=8192, fail_with=SoftTimeLimitExceeded())
        result = _crawl(FakeResponse(PAGE_HTML), favicon)
        assert result == {"title": None, "favicon": DEFAULT_FAVICON_URI, "url": PAGE_URL, "favicon_url": None}
        assert favicon.closed


@pytest.mark.unit
@pytest.mark.django_db
class TestWebhookSoftTimeLimit:
    def _deliver(self, workspace, **fetch):
        webhook = Webhook.objects.create(workspace=workspace, url="https://example.com/hook")
        with patch.object(webhook_task, "pinned_fetch", **fetch):
            webhook_send_task(
                webhook_id=str(webhook.id),
                slug=workspace.slug,
                event="issue",
                event_data={"id": "1"},
                action="POST",
                current_site="https://hangar.example.com",
                activity=None,
            )

    def test_soft_limit_during_connect_is_logged_and_retried(self, workspace):
        with pytest.raises(requests.RequestException):
            self._deliver(workspace, side_effect=SoftTimeLimitExceeded())
        assert WebhookLog.objects.get().response_status == "500"
        assert Webhook.objects.get().is_active is True

    def test_soft_limit_during_the_body_is_logged_retried_and_closes(self, workspace):
        response = FakeResponse(b"x" * 100_000, fail_after=8192, fail_with=SoftTimeLimitExceeded())
        with pytest.raises(requests.RequestException):
            self._deliver(workspace, return_value=response)
        assert response.closed
        assert WebhookLog.objects.get().response_status == "500"
        assert Webhook.objects.get().is_active is True
