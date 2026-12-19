# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Constant-time comparison of a presented secret with the expected one.

``hmac.compare_digest`` raises on a ``str`` that is not ASCII, so a token, state
or cookie a client sends with any other character answered 500 instead of being
refused. Both sides are compared as UTF-8 bytes; a lone surrogate (valid JSON,
not encodable as UTF-8) is carried through with ``surrogatepass`` and simply
does not match. Anything that is not a string, and an empty string on either
side, never matches.
"""

import hmac


def secret_equals(presented, expected) -> bool:
    if not isinstance(presented, str) or not isinstance(expected, str):
        return False
    if not presented or not expected:
        return False
    return hmac.compare_digest(
        presented.encode("utf-8", "surrogatepass"),
        expected.encode("utf-8", "surrogatepass"),
    )
