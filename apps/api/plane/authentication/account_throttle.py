# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Fork (see FORK.md): a sign-in budget per submitted account.

Every route that checks a password or a magic code, or that issues a code or
creates an account from a submitted email, spends one unit of a budget keyed on
that email, on top of the per-address ``AuthenticationThrottle``. The address
comes from ``X-Forwarded-For``, which a client can influence unless
``NUM_PROXIES`` matches the deployment's proxy chain; the account budget does
not depend on it.

Rules:

- The key is an HMAC-SHA256 of the trimmed, lowercased email under
  ``SECRET_KEY``. No email appears in a cache key.
- Any non-empty identifier spends budget, whether an account exists or not, and
  before anything looks the account up, so the throttle answers the same for a
  known and an unknown email and never runs after a credential check.
- A refusal is the per-address refusal: 429 with ``RATE_LIMIT_EXCEEDED`` on the
  JSON routes, a redirect carrying ``RATE_LIMIT_EXCEEDED`` on the form routes.
- A successful sign-in does not clear the budget, so knowing one valid
  credential does not buy more guesses against the account.
"""

# Python imports
import hashlib
import hmac

# Django imports
from django.conf import settings

# Third party imports
from rest_framework.throttling import SimpleRateThrottle

_KEY_CONTEXT = b"hangar.account-signin.v1\x00"


def normalise_identifier(value):
    """The submitted email as the views compare it: trimmed and lowercased."""
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def account_ident(value):
    """A keyed hash of the normalised identifier, or None when there is none."""
    normalised = normalise_identifier(value)
    if not normalised:
        return None
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        _KEY_CONTEXT + normalised.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class AccountSignInThrottle(SimpleRateThrottle):
    """Per-account budget (``ACCOUNT_SIGNIN_RATE_LIMIT``, default ``20/hour``).

    Built per request with the submitted identifier. Without one the request
    is not counted: no credential check runs without an email.
    """

    scope = "account_signin"

    def __init__(self, identifier):
        self.identifier = identifier
        super().__init__()

    def get_rate(self):
        # Read when the throttle is built rather than at import, so the
        # validated setting (plane.settings.common) is the only source.
        return settings.ACCOUNT_SIGNIN_RATE_LIMIT

    def get_cache_key(self, request, view):
        ident = account_ident(self.identifier)
        if ident is None:
            return None
        return self.cache_format % {"scope": self.scope, "ident": ident}


def account_signin_throttle_allows(request, identifier):
    """Spend one unit of the account's budget; False when it is spent."""
    return AccountSignInThrottle(identifier).allow_request(request, None)


def enforce_account_signin_throttle(view, request, identifier):
    """For a DRF view: refuse through ``view.throttled`` like the per-address limit.

    ``view.throttled`` raises ``Throttled``, which the authentication exception
    handler turns into the same 429 ``RATE_LIMIT_EXCEEDED`` body.
    """
    throttle = AccountSignInThrottle(identifier)
    if not throttle.allow_request(request, view):
        view.throttled(request, throttle.wait())
