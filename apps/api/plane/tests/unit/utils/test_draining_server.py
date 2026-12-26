# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A server that stops still answers requests on the connections it has."""

import ast
import asyncio
import importlib.util
import socket
import time
from pathlib import Path

import pytest
from uvicorn import Config

from plane.utils.draining_server import DrainingServer

REQUEST = b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 2\r\n\r\nhi"


async def _app(scope, receive, send):
    if scope["type"] != "http":
        return
    await receive()
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
    await send({"type": "http.response.body", "body": b"ok"})


async def _ask(reader, writer):
    writer.write(REQUEST)
    await writer.drain()
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    assert await reader.readexactly(2) == b"ok"
    return head.lower()


async def _scenario(notify=None):
    listener = socket.create_server(("127.0.0.1", 0))
    address = listener.getsockname()
    server = DrainingServer(Config(_app, log_config=None, lifespan="off", timeout_keep_alive=1, callback_notify=notify))
    serving = asyncio.create_task(server._serve([listener]))
    while not server.started:
        await asyncio.sleep(0.01)

    kept = await asyncio.open_connection(*address)
    before = await _ask(*kept)
    server.should_exit = True
    await asyncio.sleep(0.3)

    # The connection from before the stop, and one opened during it.
    during = await _ask(*kept)
    fresh = await _ask(*await asyncio.open_connection(*address))

    # Both were asked to close, so the server ends on its own.
    await asyncio.wait_for(serving, 10)
    return before, during, fresh, await kept[0].read()


@pytest.mark.unit
def test_requests_during_the_stop_are_answered_and_close_their_connection():
    before, during, fresh, rest = asyncio.run(_scenario())

    assert b"connection: close" not in before
    assert b"connection: close" in during
    assert b"connection: close" in fresh
    assert rest == b""


@pytest.mark.unit
def test_gunicorn_hears_from_the_worker_when_the_stop_starts_and_when_the_drain_ends():
    """gunicorn kills a worker 30 seconds after its last sign of life. A request
    accepted during the stop gets that time from the end of the drain."""
    heard = []

    async def notify():
        heard.append(time.monotonic())

    asyncio.run(_scenario(notify))

    # The first is from uvicorn's main loop. Between the last two lie the
    # keep-alive timeout of one second and half a second more.
    _, stop_started, drain_ended = heard
    assert drain_ended - stop_started >= 1.5


def _serve_method(path, class_name):
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            method = next(n for n in node.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_serve")
            return "\n".join(ast.unparse(statement) for statement in method.body)


@pytest.mark.unit
def test_the_worker_still_copies_the_method_of_the_installed_uvicorn():
    """Read as text: this image has no gunicorn, which both files import."""
    uvicorn = Path(importlib.util.find_spec("uvicorn").origin).parent
    copied = _serve_method(uvicorn / "workers.py", "UvicornWorker")
    ours = _serve_method(Path(__file__).resolve().parents[3] / "gunicorn_worker.py", "DrainingUvicornWorker")

    assert ours == copied.replace("Server(", "DrainingServer(")
