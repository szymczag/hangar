# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The first proof of an account's mailbox ends the access that came before it.

Anyone can sign up with a password for an address they do not own. Until the
address is proven, whatever access the account has -- its password, its
sessions, its API tokens -- may belong to someone else. When the mailbox is
proven for the first time (``is_email_verified`` going from false to true), that
access ends, and only then is the account marked verified, so a cleanup that
fails runs again on the next proof.

Instance administrators are exempt: the administrator created at setup signs in
with the password chosen there and has never proven the address.
"""

import uuid

from plane.db.models import APIToken
from plane.ext.auth.sessions import end_user_sessions
from plane.license.models import InstanceAdmin


def end_unverified_access(user):
    """End every session and API token of the account. Call after its new password is saved."""
    end_user_sessions(user)
    APIToken.objects.filter(user=user, is_active=True).update(is_active=False)


def prove_mailbox(user, *, rotate_password):
    """Record a proof of the account's mailbox, ending earlier access if it is the first.

    ``rotate_password`` replaces the password with an unusable random one, for a
    proof that did not set a password (magic code, provider sign-in). A password
    reset passes False: the new password is the one the mailbox owner chose, and
    it must already be saved.
    """
    if user.is_email_verified:
        return
    fields = ["is_email_verified", "updated_at"]
    if not InstanceAdmin.objects.filter(user=user).exists():
        if rotate_password:
            # Saved on its own first, so the old password cannot open a session
            # after the sessions are ended.
            user.set_password(uuid.uuid4().hex)
            user.save(update_fields=["password", "updated_at"])
            # The account now signs in by mailbox; set-password lets the owner choose one.
            user.is_password_autoset = True
            fields.append("is_password_autoset")
        end_unverified_access(user)
    user.is_email_verified = True
    user.save(update_fields=fields)
