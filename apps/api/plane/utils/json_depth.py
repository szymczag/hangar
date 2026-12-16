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

import base64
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


def json_depth_exceeds(text, limit=MAX_REQUEST_JSON_DEPTH):
    """Whether JSON text opens more than ``limit`` nested arrays or objects.

    ``text`` is the ``str`` the decoder will read; bytes are refused (TypeError)
    because their meaning depends on an encoding the scan would have to guess.
    Decode bytes with ``decode_json_bytes`` (what ``json.loads`` does) and scan
    and parse that same string, or call ``loads``.

    Linear and non-recursive, so it is safe on any input before ``json.loads``.
    Brackets inside strings do not count. Escapes are paired left to right as
    the decoder pairs them: escaped backslashes first, then escaped quotes, so
    an escaped quote never ends a string. For text that is not valid JSON the
    answer is never lower than the depth the decoder reaches before it stops at
    the first error.
    """
    if not isinstance(text, str):
        raise TypeError(f"json_depth_exceeds reads str, not {type(text).__name__}")
    # UTF-8 keeps every ASCII character as the same single byte and never uses
    # those bytes inside a multi-byte sequence, so the structure is unchanged.
    content = text.encode("utf-8", errors="surrogatepass")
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


def decode_json_bytes(content):
    """Decode JSON bytes exactly as ``json.loads`` does: UTF-8, -16 or -32, detected from the first bytes.

    Raises UnicodeDecodeError (a ValueError) for bytes that are not valid in the detected encoding.
    """
    content = bytes(content)
    return content.decode(json.detect_encoding(content), "surrogatepass")


def loads(content, limit=MAX_REQUEST_JSON_DEPTH, **kwargs):
    """``json.loads`` that raises JSONTooDeepError, before decoding, for text nested deeper than ``limit``.

    Bytes are decoded once, as ``json.loads`` would, and the depth is checked
    on that string, which is then the one parsed.
    """
    if isinstance(content, (bytes, bytearray, memoryview)):
        content = decode_json_bytes(content)
    if not isinstance(content, str):
        raise TypeError(f"the JSON object must be str or bytes, not {type(content).__name__}")
    if json_depth_exceeds(content, limit):
        raise JSONTooDeepError(limit)
    return json.loads(content, **kwargs)


# JOSE headers, ID token claims and WebAuthn client data are a few levels deep.
MAX_TOKEN_JSON_DEPTH = 32


def _base64url_bytes(segment):
    """Decode base64url as PyJWT and py_webauthn do (padding added, other characters discarded)."""
    if isinstance(segment, str):
        segment = segment.encode("utf-8")
    return base64.urlsafe_b64decode(segment + b"=" * (-len(segment) % 4))


def base64url_json_exceeds(segment, limit=MAX_TOKEN_JSON_DEPTH):
    """Whether a base64url-encoded JSON document is nested deeper than ``limit``.

    Decoded as the libraries decode it (base64url, then the encoding
    ``json.loads`` detects). A segment that does not decode is not JSON the
    library could parse and is left to the library to refuse.
    """
    try:
        text = decode_json_bytes(_base64url_bytes(segment))
    except (ValueError, TypeError):
        return False
    return json_depth_exceeds(text, limit)


def jwt_json_exceeds(token, limit=MAX_TOKEN_JSON_DEPTH):
    """Whether a compact JWS/JWT's header or payload is nested deeper than ``limit``.

    Checked before the token reaches PyJWT, which decodes both segments with
    ``json.loads``. A value that is not a compact token is left to PyJWT.
    """
    if isinstance(token, str):
        token = token.encode("utf-8")
    if not isinstance(token, bytes):
        return False
    # Split as PyJWT splits: the signature after the last dot, the header before the first.
    signing_input = token.rsplit(b".", 1)[0]
    header, _, payload = signing_input.partition(b".")
    return base64url_json_exceeds(header, limit) or base64url_json_exceeds(payload, limit)
