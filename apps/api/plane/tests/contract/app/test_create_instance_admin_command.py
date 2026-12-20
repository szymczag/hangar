# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""create_instance_admin promotes only an account whose address is verified.

Instance administrators are exempt from the first proof of the mailbox ending
earlier access, so promoting an unverified account would let whoever holds its
password keep it. The operator may still do so knowingly with a flag.
"""

import uuid
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from plane.license.models import Instance, InstanceAdmin
from plane.tests.factories import UserFactory


@pytest.fixture
def instance(db):
    return Instance.objects.create(
        instance_name="Corp Hangar",
        instance_id=str(uuid.uuid4()),
        current_version="0.1.0-rc.99",
        domain="hangar.corp.example",
        last_checked_at=timezone.now(),
        is_setup_done=True,
    )


def _user(verified):
    user = UserFactory()
    user.is_email_verified = verified
    user.save(update_fields=["is_email_verified"])
    return user


@pytest.mark.contract
@pytest.mark.django_db
def test_refuses_an_unverified_account(instance):
    user = _user(verified=False)

    with pytest.raises(CommandError, match="not verified"):
        call_command("create_instance_admin", user.email)

    assert not InstanceAdmin.objects.filter(user=user).exists()


@pytest.mark.contract
@pytest.mark.django_db
def test_promotes_an_unverified_account_with_the_flag_and_warns(instance):
    user = _user(verified=False)
    err = StringIO()

    call_command("create_instance_admin", user.email, "--allow-unverified-email", stderr=err, stdout=StringIO())

    assert InstanceAdmin.objects.filter(user=user, instance=instance).exists()
    assert "not verified" in err.getvalue()


@pytest.mark.contract
@pytest.mark.django_db
def test_promotes_a_verified_account(instance):
    user = _user(verified=True)

    call_command("create_instance_admin", user.email, stdout=StringIO())

    assert InstanceAdmin.objects.filter(user=user, instance=instance).exists()
