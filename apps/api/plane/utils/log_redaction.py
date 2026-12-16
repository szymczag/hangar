# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Credential redaction for request logs and the API activity log.

Pure functions, no Django imports, so they can be unit tested on plain values.
The rules follow the live server's logger (``packages/logger/src/redact.ts``):

* a header is a credential when its name contains cookie, auth, session, token,
  secret, password, passwd, passphrase, jwt, csrf, xsrf, credential or
  signature, or ends in key or pwd;
* a query or JSON key is a credential when it is a credential header name;
  contains cookie, authorization, csrf, xsrf, sessionid, credential, password,
  passwd, passphrase, secret or jwt; ends in token, private key, API key,
  access key, signature, pwd or otp; or is one of the sign-in and invitation
  code names (``code``, ``magic_code``, ``invite_code`` and the like);
* the value of a URL key (``next``, ``next_path``, ``redirect``, ``return_to``,
  ``callback``, ``url``) keeps its URL with userinfo and credential query
  values redacted, one level deep: a parameter inside it that looks like a URL,
  or holds an encoded percent sign (``%25``), is replaced whole.
  A URL value over 2 KiB is a marker; a query value still encoded after one
  decode is redacted whole.

A bare ``key`` is not a credential: the public API uses it for estimate points
and attachment object names. A bare suffix ``code`` is not either, as it would
take ``reaction_code``, ``country_code`` and error codes.

Names are compared lower-cased with everything but letters and digits removed,
so ``X-CSRFToken``, ``x_csrf_token`` and ``xCsrfToken`` are the same name.
Nothing here uses a regular expression or recurses beyond the JSON depth
limit; every function does work linear in its input and stops at a fixed node
budget and depth. A body nested deeper than MAX_PARSE_DEPTH is never handed to
``json.loads``: the C decoder recurses once per level on the C stack, and a
thread's stack (a request served through asgiref, a pytest-xdist worker)
overflows long before Python's recursion limit is reached, which kills the
process instead of raising ``RecursionError``.
"""

import json
from urllib.parse import quote, unquote_plus

REDACTED = "[REDACTED]"
TRUNCATED = "[Truncated]"

# Deepest JSON nesting kept. Request bodies of the public API are at most a few
# levels deep; anything below this is replaced by TRUNCATED.
MAX_DEPTH = 10

# Deepest JSON nesting that is parsed at all. A body nested deeper is recorded
# as a size marker without being decoded; json_depth_exceeds checks it first.
MAX_PARSE_DEPTH = 32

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
    "passphrase",
    "jwt",
    "csrf",
    "xsrf",
    "credential",
    "signature",
)
_HEADER_NAME_SUFFIXES = ("key", "pwd")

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

_KEY_PARTS = (
    "cookie",
    "authorization",
    "csrf",
    "xsrf",
    "sessionid",
    "credential",
    "password",
    "passwd",
    "passphrase",
    "secret",
    "jwt",
)
_KEY_SUFFIXES = (
    "token",
    "privatekey",
    "apikey",
    "accesskey",
    "signature",
    "pwd",
    "otp",
)
_KEY_EXACT = frozenset(
    {
        "code",
        "authcode",
        "magiccode",
        "invitecode",
        "invitationcode",
        "verificationcode",
        "confirmationcode",
        "resetcode",
        "otpcode",
        "totpcode",
        "mfacode",
        "passcode",
        "recoverycode",
        "backupcode",
    }
)

# Keys whose value is a URL that may carry credentials in its query string.
_URL_KEYS = frozenset(
    {
        "next",
        "nextpath",
        "nexturl",
        "redirect",
        "redirecturl",
        "redirecturi",
        "redirectto",
        "returnto",
        "returnurl",
        "callback",
        "callbackurl",
        "url",
    }
)

# Headers whose value is a URL; its query string is redacted like the request's.
_URL_HEADERS = frozenset({"referer", "origin"})

# Path segments followed by a credential (the password-reset routes in
# plane/authentication/urls.py: auth/reset-password/<uidb64>/<token>/ and
# auth/spaces/reset-password/...). Used when the request did not resolve to a
# route, so no URL argument names the token segment.
CREDENTIAL_PATH_SEGMENTS = frozenset({"reset-password"})

# Longest URL value that is parsed. Longer values are stored as a marker; a
# redirect or link URL is far shorter, and the bound keeps the work per value
# small whatever the body holds.
MAX_URL_VALUE_CHARS = 2048

# Escapes that, still present after one decode, mean a value was encoded more
# than once; such a value is redacted whole rather than decoded again.
_ENCODED_SEPARATORS = ("%25", "%3f", "%3d", "%26", "%23")

# Inside a URL value, a parameter value holding any of these may be a URL with
# its own query, fragment or userinfo, and is replaced whole. An encoded percent
# sign (%25) means the value is encoded more than once and may hide any of them.
_URL_MARKERS = ("?", "#", "://", "@")
_ENCODED_URL_MARKERS = ("%3f", "%23", "%40", "%3a%2f%2f", "%25")


def _normalise(name):
    return "".join(ch for ch in str(name).lower() if ch.isascii() and ch.isalnum())


def is_sensitive_header(name):
    """Whether a request or response header carries a credential."""
    normalised = _normalise(name)
    if normalised in _SENSITIVE_HEADER_NAMES:
        return True
    return normalised.endswith(_HEADER_NAME_SUFFIXES) or any(part in normalised for part in _HEADER_NAME_PARTS)


def is_sensitive_key(name):
    """Whether a query parameter or JSON property holds a credential."""
    normalised = _normalise(name)
    if normalised in _SENSITIVE_HEADER_NAMES or normalised in _KEY_EXACT:
        return True
    return any(part in normalised for part in _KEY_PARTS) or normalised.endswith(_KEY_SUFFIXES)


def is_url_key(name):
    """Whether a query parameter or JSON property holds a URL to redact with ``redact_url``."""
    return _normalise(name) in _URL_KEYS


def _still_encoded(text):
    """Whether text still carries an encoded percent sign or query separator after one decode."""
    lowered = text.lower()
    return any(escape in lowered for escape in _ENCODED_SEPARATORS)


def _redact_url_parameter(value):
    """Redact a percent-encoded URL parameter value of the request's own query string.

    The value is decoded once and its URL redacted at a single level; a value
    that is too long, or still encoded after that one decode, is replaced
    whole. A value with nothing to redact keeps its raw text.
    """
    if len(value) > MAX_URL_VALUE_CHARS:
        return _url_marker(len(value))
    decoded = unquote_plus(value)
    if _still_encoded(decoded):
        return REDACTED
    redacted = redact_url(decoded)
    if redacted == decoded:
        return value
    return quote(redacted, safe="/:[]@!$'()*+,;")


def redact_query_string(query, nested=False):
    """Return a raw query string with the values of credential parameters replaced.

    Other parameters keep their raw text, so the result reads like the original.
    Parameter names are matched after percent and plus decoding. In the
    request's own query string (``nested`` false) the value of a URL parameter
    is redacted one level down. Inside a URL value (``nested`` true) nothing is
    parsed again: a value that looks like a URL (it holds ``?``, ``#``,
    ``://`` or ``@``, raw or percent-encoded, or an encoded percent sign
    ``%25``) is replaced whole, so the work stays linear and nothing recurses.
    """
    if not query:
        return query or ""
    parts = query.split("&")
    kept = []
    for index, part in enumerate(parts):
        if index >= MAX_NODES:
            kept.append(TRUNCATED)
            break
        name, separator, value = part.partition("=")
        decoded_name = unquote_plus(name) if separator else ""
        if separator and is_sensitive_key(decoded_name):
            kept.append(f"{name}={REDACTED}")
        elif separator and not nested and is_url_key(decoded_name):
            kept.append(f"{name}={_redact_url_parameter(value)}")
        elif separator and nested and _looks_like_url(value):
            kept.append(f"{name}={REDACTED}")
        else:
            kept.append(part)
    return "&".join(kept)


def _looks_like_url(value):
    """Whether a nested parameter value may carry a URL with its own query, fragment or userinfo.

    A value with an encoded percent sign (``%25``, any case) counts: it was
    encoded more than once and may hide any marker.
    """
    if any(marker in value for marker in _URL_MARKERS):
        return True
    lowered = value.lower()
    return any(marker in lowered for marker in _ENCODED_URL_MARKERS)


def _url_marker(length):
    return f"[URL, {length} characters]"


def _redact_userinfo(url):
    """Replace userinfo: the text before the last ``@`` of the authority.

    The authority starts after ``scheme://`` or a leading scheme-relative
    ``//`` and ends at the first ``/``, ``?`` or ``#`` after that.
    """
    if url.startswith("//"):
        scheme, rest = "", url[2:]
    else:
        scheme, separator, rest = url.partition("://")
        # A "://" after the first "/", "?" or "#" is in the path or query, not a scheme.
        if not separator or not scheme or any(delimiter in scheme for delimiter in "/?#"):
            return url
        scheme += ":"
    authority_end = len(rest)
    for delimiter in "/?#":
        position = rest.find(delimiter)
        if position != -1 and position < authority_end:
            authority_end = position
    authority = rest[:authority_end]
    if "@" not in authority:
        return url
    host = authority.rpartition("@")[2]
    return f"{scheme}//{REDACTED}@{host}{rest[authority_end:]}"


def redact_url(url):
    """Redact a URL value: userinfo, credential query values, and the fragment.

    Single level: a parameter value inside it that looks like a URL is replaced
    whole, not parsed again. A URL longer than MAX_URL_VALUE_CHARS is replaced by a marker
    without being parsed.
    """
    if not url:
        return url
    url = str(url)
    if len(url) > MAX_URL_VALUE_CHARS:
        return _url_marker(len(url))
    url = _redact_userinfo(url.partition("#")[0])
    base, separator, query = url.partition("?")
    if not separator:
        return base
    return f"{base}?{redact_query_string(query, nested=True)}"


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
    """Replace path segments that carry a credential.

    ``url_kwargs`` are the resolved URL keyword arguments (``resolver_match.kwargs``);
    for ``reset-password/<uidb64>/<token>/`` the token segment is replaced. When
    no argument names a credential (the path did not resolve, or resolved
    elsewhere), a path with a ``reset-password`` segment, compared lower-cased
    with repeated slashes collapsed, is cut after that segment.
    """
    if not path:
        return path
    secrets = {str(value) for key, value in (url_kwargs or {}).items() if value and is_sensitive_key(key)}
    if secrets:
        return "/".join(REDACTED if segment in secrets else segment for segment in path.split("/"))
    segments = [segment for segment in path.lower().split("/") if segment]
    for index, segment in enumerate(segments):
        # A segment may carry ;parameters (reset-password;x); match the name before them.
        if segment.partition(";")[0] in CREDENTIAL_PATH_SEGMENTS and index + 1 < len(segments):
            return "/" + "/".join(segments[: index + 1]) + "/" + REDACTED
    return path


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
                elif isinstance(item, str) and is_url_key(key):
                    budget[0] -= 1
                    result[key] = redact_url(item)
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


# Every byte value except the JSON structural characters that matter for
# nesting: brackets, braces and the string delimiter.
_NOT_STRUCTURAL = bytes(byte for byte in range(256) if byte not in b'[]{}"')


def json_depth_exceeds(content, limit=MAX_PARSE_DEPTH):
    """Whether JSON text opens more than ``limit`` nested arrays or objects.

    Linear and non-recursive, so it is safe on any input before ``json.loads``.
    Brackets inside strings do not count. Escapes are paired left to right as
    the decoder pairs them: escaped backslashes first, then escaped quotes, so
    an escaped quote never ends a string. For text that is not
    valid JSON the answer is never lower than the depth the decoder reaches
    before it stops at the first error.
    """
    if isinstance(content, str):
        content = content.encode("utf-8", errors="replace")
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


def _non_json_marker(size):
    return f"[Non-JSON body, {size} bytes]"


def redact_body(content, max_chars=MAX_STORED_BODY_CHARS):
    """Return what the activity log stores for a request body.

    A JSON body is stored redacted as compact JSON, cut to ``max_chars`` with a
    marker naming the full size. Anything else (form data, multipart uploads,
    binary or undecodable content, malformed, over-large or over-deep JSON) is
    stored as a marker with its size only. An empty body is None.
    """
    if not content:
        return None
    if isinstance(content, str):
        content = content.encode("utf-8", errors="replace")
    size = len(content)
    if size > MAX_PARSE_BYTES or json_depth_exceeds(content):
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
