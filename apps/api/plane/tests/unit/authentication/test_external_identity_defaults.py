# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Profile values an identity provider leaves out are stored as "", never None.

The user columns they are written to are NOT NULL.
"""

import pytest

from plane.authentication.services.federated_auth import ExternalIdentity

pytestmark = pytest.mark.unit


def _identity(**profile):
    return ExternalIdentity(
        provider="oidc",
        issuer="https://idp.test",
        subject="subject",
        subject_format="",
        email="user@plane.so",
        email_verified=True,
        **profile,
    )


def test_missing_profile_values_become_empty():
    identity = _identity(first_name=None, last_name=None, avatar_url=None)

    assert (identity.first_name, identity.last_name, identity.avatar_url) == ("", "", "")


def test_present_profile_values_are_kept():
    identity = _identity(first_name="Ada", last_name="Lovelace", avatar_url="https://idp.test/a.png")

    assert (identity.first_name, identity.last_name, identity.avatar_url) == (
        "Ada",
        "Lovelace",
        "https://idp.test/a.png",
    )
