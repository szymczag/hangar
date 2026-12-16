# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Nesting-depth check for untrusted JSON, run before it is decoded.

Rule: untrusted JSON (a request body, a form field, a query parameter, a
response from another server) is checked with ``json_depth_exceeds`` before it
reaches a recursive decoder, and refused when it is nested deeper than the
caller's limit.

The C decoder behind ``json.loads`` recurses once per nesting level on the C
stack. On a thread -- Django's synchronous code runs on asgiref worker threads
under the ASGI server -- the stack overflows long before Python's recursion
limit is reached (about 8,200 levels on the 1 MiB thread stack of the API
image, about 127 bytes a level), and the process dies with SIGSEGV instead of
raising ``RecursionError``.

Pure functions, no Django imports.
"""

import json

# Deepest JSON accepted from a client: request bodies, form fields and query
# parameters. Rich-text documents are the deepest legitimate payloads: each
# nested list costs four levels (list, its content, list item, its content),
# each nested table six, and a text node's marks three. 256 holds a document
# with about sixty nested lists inside a callout in a table, far beyond what the
# editor produces in practice, and uses about 32 KiB of a thread's 1 MiB stack
# (3% of the depth at which it overflows).
MAX_REQUEST_JSON_DEPTH = 256

# Every byte value except the JSON structural characters that matter for
# nesting: brackets, braces and the string delimiter.
_NOT_STRUCTURAL = bytes(byte for byte in range(256) if byte not in b'[]{}"')


class JSONTooDeepError(ValueError):
    """JSON text nested deeper than the caller's limit. A ValueError, like a decode error."""

    def __init__(self, limit):
        super().__init__(f"JSON nested deeper than {limit} levels")
        self.limit = limit


def json_depth_exceeds(content, limit=MAX_REQUEST_JSON_DEPTH):
    """Whether JSON text opens more than ``limit`` nested arrays or objects.

    Linear and non-recursive, so it is safe on any input before ``json.loads``.
    ``content`` is ``str`` or UTF-8 ``bytes``; text in another encoding is
    decoded first. Brackets inside strings do not count. Escapes are paired
    left to right as the decoder pairs them: escaped backslashes first, then
    escaped quotes, so an escaped quote never ends a string. For text that is
    not valid JSON the answer is never lower than the depth the decoder reaches
    before it stops at the first error.
    """
    if isinstance(content, str):
        content = content.encode("utf-8", errors="replace")
    content = bytes(content)
    structural = content.replace(b"\\\\", b"").replace(b'\\"', b"").translate(None, _NOT_STRUCTURAL)
    # Even pieces lie outside strings, odd pieces inside them.
    outside = b"".join(structural.split(b'"')[::2])
    if outside.count(b"[") + outside.count(b"{") <= limit:
        return False
    depth = 0
    for byte in outside:
        if byte in b"[{":
            depth += 1
            if depth > limit:
                return True
        else:
            depth -= 1
    return False


def loads(content, limit=MAX_REQUEST_JSON_DEPTH, **kwargs):
    """``json.loads`` that raises JSONTooDeepError, before decoding, for text nested deeper than ``limit``."""
    if json_depth_exceeds(content, limit):
        raise JSONTooDeepError(limit)
    return json.loads(content, **kwargs)
