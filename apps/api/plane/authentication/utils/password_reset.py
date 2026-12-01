# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Fork (see FORK.md): who may reset a password, and where the link points.

Issuing a reset link (the forgotten-password task) and using one (the reset
endpoints) ask the same question here, so an account that may not receive a
link cannot use one either.
"""

# Python imports
from urllib.parse import urlencode

# Django imports
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.encoding import smart_bytes
from django.utils.http import urlsafe_base64_encode

# Module imports
from plane.authentication.utils.account_state import is_deactivated
from plane.authentication.utils.federated_password import is_password_managed_by_provider
from plane.authentication.utils.host import base_host

# The surfaces a reset link can point to, and the base_host flag for each.
RESET_SURFACES = {"app": {"is_app": True}, "space": {"is_space": True}}


def may_reset_password(user) -> bool:
    """Whether the account may be sent, and may use, a password reset link.

    No for an account that does not exist, was deactivated, is a service
    account (bot), or is bound to an identity provider (it has no Hangar
    password). An account whose password was set automatically but that is not
    federated -- one that signs in with magic codes -- may: that is how it
    chooses a password. So may a provisioned account that has not signed in
    yet, as sign-in would let it in.
    """
    return (
        user is not None and not is_deactivated(user) and not user.is_bot and not is_password_managed_by_provider(user)
    )


def generate_password_token(user):
    uidb64 = urlsafe_base64_encode(smart_bytes(user.id))
    token = PasswordResetTokenGenerator().make_token(user)

    return uidb64, token


def is_reset_surface(surface) -> bool:
    """Whether ``surface`` names a surface a reset link can point to."""
    return isinstance(surface, str) and surface in RESET_SURFACES


def reset_site(surface):
    """The configured base URL for ``surface`` (``app`` or ``space``), or None.

    None when the surface is not recognised (see ``is_reset_surface``) or when
    the settings give it no base URL. Read from settings only; a task never
    takes a link base from its message.
    """
    if not is_reset_surface(surface):
        return None
    try:
        site = base_host(request=None, **RESET_SURFACES[surface])
    except TypeError:
        # The space base is built by concatenation, which fails without a
        # configured origin; the app base is then simply None.
        return None
    return site or None


# The path of the reset page under each surface's base URL. The app serves
# apps/web's accounts/reset-password; space serves apps/space's page of the
# same path under its base path (apps/space/app/routes.ts).
RESET_PAGE_PATH = "accounts/reset-password/"


def reset_link(site, uidb64, token, email):
    query = urlencode({"uidb64": uidb64, "token": token, "email": email})
    return f"{site.rstrip('/')}/{RESET_PAGE_PATH}?{query}"


def space_reset_page(request, params):
    """Space's reset page with ``params`` in its query: where a refused space reset returns.

    Fork (see FORK.md): the space base URL ends in a slash, so the path is
    joined after stripping it; the page is the one the mailed link opens.
    """
    site = base_host(request=request, is_space=True)
    return f"{site.rstrip('/')}/{RESET_PAGE_PATH}?{urlencode(params)}"


def space_sign_in_after_reset(request):
    """Space's sign-in page, told that the password was reset (``success=True``)."""
    site = base_host(request=request, is_space=True)
    return f"{site.rstrip('/')}/?{urlencode({'success': True})}"
