# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Credential redaction for request logs and the API activity log.

Pure functions, no Django imports, so they can be unit tested on plain values.
The rules match the live server's logger (``packages/logger/src/redact.ts``):

* a header is a credential when its name contains cookie, auth, session, token,
  secret, password, passwd, csrf, xsrf, credential or signature, or ends in key;
* a query or JSON key is a credential when it is a credential header name,
  contains cookie, authorization, csrf, xsrf, sessionid or credential, ends in
  token, secret, secret key, private key, password, passwd, API key or
  signature, or is exactly ``code`` or ``otp`` (sign-in and invitation codes).

Names are compared lower-cased with everything but letters and digits removed,
so ``X-CSRFToken``, ``x_csrf_token`` and ``xCsrfToken`` are the same name.
Nothing here uses a regular expression; every function does work linear in
its input and stops at a fixed node budget and depth.
"""

import json
from urllib.parse import unquote_plus

REDACTED = "[REDACTED]"
TRUNCATED = "[Truncated]"

# Deepest JSON nesting kept. Request bodies of the public API are at most a few
# levels deep; anything below this is replaced by TRUNCATED.
MAX_DEPTH = 10

# Most JSON containers and scalars, or query parameters, visited per value.
# Beyond it the rest is replaced by TRUNCATED, so a huge array costs no more
# than this many steps.
MAX_NODES = 5000

# Largest request body that is parsed at all. Larger bodies are recorded as a
# size marker without being decoded.
MAX_PARSE_BYTES = 1024 * 1024

# Longest stored body, in characters, after redaction. 16 KiB keeps a whole
# work item, comment or page payload of the public API while bounding what one
# request adds to the activity log table for the whole retention period.
MAX_STORED_BODY_CHARS = 16 * 1024

_HEADER_NAME_PARTS = (
    "cookie",
    "auth",
    "session",
    "token",
    "secret",
    "password",
    "passwd",
    "csrf",
    "xsrf",
    "credential",
    "signature",
)

_SENSITIVE_HEADER_NAMES = frozenset(
    {
        "cookie",
        "setcookie",
        "authorization",
        "proxyauthorization",
        "xapikey",
        "xcsrftoken",
        "xxsrftoken",
        "liveserversecretkey",
        "xadminsecretkey",
    }
)

_KEY_PARTS = ("cookie", "authorization", "csrf", "xsrf", "sessionid", "credential")
_KEY_SUFFIXES = (
    "token",
    "secret",
    "secretkey",
    "privatekey",
    "password",
    "passwd",
    "apikey",
    "signature",
)
_KEY_EXACT = frozenset({"code", "otp"})

# Headers whose value is a URL; its query string is redacted like the request's.
_URL_HEADERS = frozenset({"referer", "origin"})


def _normalise(name):
    return "".join(ch for ch in str(name).lower() if ch.isascii() and ch.isalnum())


def is_sensitive_header(name):
    """Whether a request or response header carries a credential."""
    normalised = _normalise(name)
    if normalised in _SENSITIVE_HEADER_NAMES:
        return True
    return normalised.endswith("key") or any(part in normalised for part in _HEADER_NAME_PARTS)


def is_sensitive_key(name):
    """Whether a query parameter or JSON property holds a credential."""
    normalised = _normalise(name)
    if normalised in _SENSITIVE_HEADER_NAMES or normalised in _KEY_EXACT:
        return True
    return any(part in normalised for part in _KEY_PARTS) or normalised.endswith(_KEY_SUFFIXES)


def redact_query_string(query):
    """Return a raw query string with the values of credential parameters replaced.

    Other parameters keep their raw text, so the result reads like the original.
    Parameter names are matched after percent and plus decoding.
    """
    if not query:
        return query or ""
    parts = query.split("&")
    kept = []
    for index, part in enumerate(parts):
        if index >= MAX_NODES:
            kept.append(TRUNCATED)
            break
        name, separator, _value = part.partition("=")
        if separator and is_sensitive_key(unquote_plus(name)):
            kept.append(f"{name}={REDACTED}")
        else:
            kept.append(part)
    return "&".join(kept)


def redact_url(url):
    """Redact the query string of a URL and drop its fragment."""
    if not url:
        return url
    url = str(url).partition("#")[0]
    base, separator, query = url.partition("?")
    if not separator:
        return base
    return f"{base}?{redact_query_string(query)}"


def redact_headers(headers):
    """Return a dict of headers with credential values replaced.

    ``Referer`` and ``Origin`` keep their URL with credential query parameters
    redacted.
    """
    redacted = {}
    for name, value in headers.items():
        if is_sensitive_header(name):
            redacted[name] = REDACTED
        elif _normalise(name) in _URL_HEADERS:
            redacted[name] = redact_url(value)
        else:
            redacted[name] = value
    return redacted


def redact_path(path, url_kwargs=None):
    """Replace path segments captured by a credential URL argument.

    ``url_kwargs`` are the resolved URL keyword arguments (``resolver_match.kwargs``);
    for ``reset-password/<uidb64>/<token>/`` the token segment is replaced.
    """
    if not path or not url_kwargs:
        return path
    secrets = {str(value) for key, value in url_kwargs.items() if value and is_sensitive_key(key)}
    if not secrets:
        return path
    return "/".join(REDACTED if segment in secrets else segment for segment in path.split("/"))


def redact_data(value, max_depth=MAX_DEPTH, max_nodes=MAX_NODES):
    """Return a copy of decoded JSON with credential values replaced at any depth.

    Containers deeper than ``max_depth`` and everything after ``max_nodes``
    visited values become TRUNCATED. Cycles cannot come from JSON; the depth
    limit also ends any that a caller builds.
    """
    budget = [max_nodes]

    def walk(node, depth):
        if budget[0] <= 0:
            return TRUNCATED
        budget[0] -= 1
        if isinstance(node, dict):
            if depth >= max_depth:
                return TRUNCATED
            result = {}
            for key, item in node.items():
                if budget[0] <= 0:
                    result[TRUNCATED] = TRUNCATED
                    break
                if is_sensitive_key(key):
                    budget[0] -= 1
                    result[key] = REDACTED
                else:
                    result[key] = walk(item, depth + 1)
            return result
        if isinstance(node, (list, tuple)):
            if depth >= max_depth:
                return TRUNCATED
            result = []
            for item in node:
                if budget[0] <= 0:
                    result.append(TRUNCATED)
                    break
                result.append(walk(item, depth + 1))
            return result
        if isinstance(node, (bytes, bytearray, memoryview)):
            return f"[Binary {len(node)} bytes]"
        return node

    return walk(value, 0)


def _non_json_marker(size):
    return f"[Non-JSON body, {size} bytes]"


def redact_body(content, max_chars=MAX_STORED_BODY_CHARS):
    """Return what the activity log stores for a request body.

    A JSON body is stored redacted as compact JSON, cut to ``max_chars`` with a
    marker naming the full size. Anything else (form data, multipart uploads,
    binary or undecodable content, malformed or over-large JSON) is stored as a
    marker with its size only. An empty body is None.
    """
    if not content:
        return None
    if isinstance(content, str):
        content = content.encode("utf-8", errors="replace")
    size = len(content)
    if size > MAX_PARSE_BYTES:
        return _non_json_marker(size)
    try:
        parsed = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return _non_json_marker(size)
    try:
        serialised = json.dumps(redact_data(parsed), ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError):
        return _non_json_marker(size)
    if len(serialised) > max_chars:
        return f"{serialised[:max_chars]}...[Truncated, {len(serialised)} characters]"
    return serialised
