# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The first proof of an account's mailbox ends the access that came before it.

Anyone can sign up with a password for an address they do not own. Until the
address is proven, whatever access the account has -- its password, its
sessions, its API tokens -- may belong to someone else. When the mailbox is
proven for the first time (``is_email_verified`` going from false to true), that
access ends and the account is marked verified in one transaction, holding the
account's row: a cleanup that fails leaves the account unverified, so it runs
again on the next proof, and two proofs at once do the work once.

Instance administrators are exempt: the administrator created at setup signs in
with the password chosen there and has never proven the address.
"""

import uuid

from django.db import transaction

from plane.db.models import APIToken, User
from plane.ext.auth.sessions import end_user_sessions
from plane.license.models import InstanceAdmin


def end_unverified_access(user):
    """End every session and API token of the account."""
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
    with transaction.atomic():
        account = User.objects.select_for_update().get(pk=user.pk)
        if not account.is_email_verified:
            fields = ["is_email_verified", "updated_at"]
            if not InstanceAdmin.objects.filter(user=account).exists():
                if rotate_password:
                    # The account now signs in by mailbox; set-password lets the owner choose one.
                    account.set_password(uuid.uuid4().hex)
                    account.is_password_autoset = True
                    fields += ["password", "is_password_autoset"]
                end_unverified_access(account)
            account.is_email_verified = True
            account.save(update_fields=fields)
    # The caller goes on with its own copy of the account; it must not save the old values back.
    for field in ("password", "is_password_autoset", "is_email_verified", "updated_at"):
        setattr(user, field, getattr(account, field))
