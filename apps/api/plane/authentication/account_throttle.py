# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Fork (see FORK.md): sign-in budgets per submitted account.

On top of the per-address ``AuthenticationThrottle``, every anonymous route that
checks a password or a magic code for a submitted email spends a budget keyed on
that email. The address comes from ``X-Forwarded-For``, which a client can
influence unless ``NUM_PROXIES`` matches the proxy chain; these budgets do not
depend on it.

Four budgets, so exhausting one never locks another:

- ``account`` (``ACCOUNT_SIGNIN_RATE_LIMIT``): password sign-in and sign-up in
  the app and on published boards.
- ``magic`` (``ACCOUNT_MAGIC_RATE_LIMIT``): magic-code generation, sign-in and
  sign-up in the app and on published boards.
- ``admin`` (``ADMIN_SIGNIN_RATE_LIMIT``): the God Mode sign-in and first
  sign-up. A God Mode attempt also records one ``account`` unit, because the
  administrator's password works in the app too, but is never refused by it.
- ``reset`` (``ACCOUNT_RESET_RATE_LIMIT``): forgotten-password requests in the
  app and on published boards. Each one may send a reset email, so the budget
  bounds the mail one address can be sent and the reset links in circulation.

One more budget is keyed on the signed-in account rather than a submitted email:
``SESSION_PASSWORD_RATE_LIMIT`` bounds how often a session can submit the
account's current password for re-confirmation (password change, email
security, God Mode re-authentication), so a session cannot be used to try
passwords faster than the sign-in form allows.

Rules:

- The key is an HMAC-SHA256 of the trimmed, lowercased email under
  ``SECRET_KEY``; no email appears in Redis.
- Only a syntactically valid email spends budget (no lookup); anything else is
  left to the view, which refuses it without checking a credential.
- A valid email spends budget whether an account exists or not, before the
  account is looked up or a credential checked.
- The count is a sliding window kept by one Lua script (prune, count, add,
  expire), so concurrent attempts cannot overrun it.
- A successful sign-in does not clear a budget. ``manage.py
  clear_signin_budget`` clears one email's budgets, and that account's
  in-session budget.
"""

# Python imports
import hashlib
import hmac
import secrets

# Django imports
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

# Third party imports
from rest_framework.throttling import SimpleRateThrottle

# Module imports
from plane.settings.redis import redis_instance

_KEY_CONTEXT = b"hangar.account-signin.v1\x00"
KEY_PREFIX = "hangar:signin_budget"

# budget name -> (key scope, setting holding its DRF rate)
BUDGETS = {
    "account": ("account_signin", "ACCOUNT_SIGNIN_RATE_LIMIT"),
    "magic": ("account_magic", "ACCOUNT_MAGIC_RATE_LIMIT"),
    "admin": ("admin_signin", "ADMIN_SIGNIN_RATE_LIMIT"),
    "reset": ("account_reset", "ACCOUNT_RESET_RATE_LIMIT"),
}

# The per-account budget for in-session password checks, keyed on the user id.
SESSION_PASSWORD_SCOPE = "session_password"
SESSION_PASSWORD_SETTING = "SESSION_PASSWORD_RATE_LIMIT"

# Sliding window in one round trip. Redis runs a script atomically, so two
# attempts cannot both read the same count. TIME is the server's clock, the
# same for every API process. Returns 1 when the attempt is recorded, 0 when
# the window is full.
_SPEND_SCRIPT = """
local now_parts = redis.call('TIME')
local now = tonumber(now_parts[1]) * 1000000 + tonumber(now_parts[2])
local window = tonumber(ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window * 1000000)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then
    return 0
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('EXPIRE', KEYS[1], window)
return 1
"""


def normalise_identifier(value):
    """The submitted email as the views compare it: trimmed and lowercased."""
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def account_ident(value):
    """A keyed hash of the normalised email, or None when it is not a valid email."""
    normalised = normalise_identifier(value)
    if not normalised:
        return None
    try:
        validate_email(normalised)
    except ValidationError:
        return None
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        _KEY_CONTEXT + normalised.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def budget_key(budget, ident):
    scope, _ = BUDGETS[budget]
    return f"{KEY_PREFIX}:{scope}:{ident}"


def _parse(setting):
    return SimpleRateThrottle.parse_rate(None, getattr(settings, setting))


def budget_rate(budget):
    """(attempts, window seconds) for a budget, from its validated setting."""
    _, setting = BUDGETS[budget]
    return _parse(setting)


def _spend_key(key, limit, window):
    recorded = redis_instance().eval(_SPEND_SCRIPT, 1, key, limit, window, secrets.token_hex(8))
    return int(recorded) == 1


def spend(budget, identifier):
    """Record one attempt against ``identifier``'s budget; False when it is spent.

    An identifier that is not a valid email is not counted and returns True:
    the view refuses it before any credential check.
    """
    ident = account_ident(identifier)
    if ident is None:
        return True
    limit, window = budget_rate(budget)
    return _spend_key(budget_key(budget, ident), limit, window)


def session_password_key(user_id):
    return f"{KEY_PREFIX}:{SESSION_PASSWORD_SCOPE}:{user_id}"


def session_password_rate():
    """(attempts, window seconds) for in-session password checks."""
    return _parse(SESSION_PASSWORD_SETTING)


def spend_session_password(user_id):
    """Record one in-session password check for ``user_id``; False when the budget is spent."""
    limit, window = session_password_rate()
    return _spend_key(session_password_key(user_id), limit, window)


def clear_session_password(user_id):
    """Delete the in-session password budget of ``user_id``; returns how many keys existed."""
    return int(redis_instance().delete(session_password_key(user_id)))


def clear(identifier, budgets=tuple(BUDGETS)):
    """Delete ``identifier``'s keys for ``budgets``; returns how many existed."""
    ident = account_ident(identifier)
    if ident is None:
        raise ValueError("not a valid email address")
    return int(redis_instance().delete(*(budget_key(budget, ident) for budget in budgets)))
