# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One definition of a deactivated account, for sign-in and password reset."""


def is_deactivated(user) -> bool:
    """Return whether the account was deactivated.

    Deactivation always sets ``last_logout_time``, so an inactive account
    without one is a provisioned account that has not signed in yet; sign-in
    activates it, and it is not deactivated.
    """
    return not user.is_active and user.last_logout_time is not None
