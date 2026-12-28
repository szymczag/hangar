# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import re
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from plane.authentication.provider.credentials.magic_code import MagicCodeProvider
from plane.authentication.rate_limit import AuthenticationThrottle
from plane.bgtasks.user_email_update_task import email_change_account_key, send_email_update_magic_code
from plane.db.models import User
from plane.mailer.retry import LONG_RETRY_DELAYS

NEW_EMAIL = "changed@plane.so"
CODES_PER_TARGET = 5


def _clear_request_throttles():
    cache.delete_pattern("throttle_authentication_*")
    cache.delete_pattern("throttle_email_verification_*")


@pytest.fixture(autouse=True)
def _clear_throttle_state():
    _clear_request_throttles()
    cache.delete_pattern("email_update_issued:*")
    yield
    _clear_request_throttles()
    cache.delete_pattern("email_update_issued:*")


@pytest.fixture
def mock_email_tasks():
    with (
        patch("plane.app.views.user.base.send_email_update_magic_code.delay") as send_code,
        patch("plane.app.views.user.base.send_email_update_confirmation.delay"),
    ):
        yield send_code


def _generate_code(client, send_code):
    response = client.post(reverse("user-email-verify-code"), {"email": NEW_EMAIL}, format="json")
    assert response.status_code == status.HTTP_200_OK
    return send_code.call_args.args[1]


def _mails_sent_by_a_later_attempt(send_code, code):
    """How many mails the task sends when it runs again with the message the API queued for ``code``."""
    (args,) = [call.args for call in send_code.call_args_list if call.args[1] == code]
    with patch("plane.bgtasks.user_email_update_task.enqueue_rendered_email") as enqueue:
        send_email_update_magic_code.apply(args=args, retries=1)
    return enqueue.call_count


def _wrong_code(code):
    return "100000" if code != "100000" else "100001"


@pytest.mark.contract
class TestUserEmailChangeVerification:
    """The email-change code allows MAX_VERIFY_ATTEMPTS tries and both endpoints are throttled per IP."""

    @pytest.mark.django_db
    def test_generated_code_is_eight_digits(self, session_client, create_user, mock_email_tasks):
        assert re.fullmatch(r"[1-9]\d{7}", _generate_code(session_client, mock_email_tasks))

    @pytest.mark.django_db
    def test_a_later_attempt_mails_only_a_code_that_still_works(self, session_client, create_user, mock_email_tasks):
        """The API leaves the task a way to see that a code was replaced or used."""
        first = _generate_code(session_client, mock_email_tasks)
        assert _mails_sent_by_a_later_attempt(mock_email_tasks, first) == 1

        second = _generate_code(session_client, mock_email_tasks)
        assert _mails_sent_by_a_later_attempt(mock_email_tasks, first) == 0
        assert _mails_sent_by_a_later_attempt(mock_email_tasks, second) == 1

        response = session_client.patch(
            reverse("user-email-update"), {"email": NEW_EMAIL, "code": second}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK
        assert _mails_sent_by_a_later_attempt(mock_email_tasks, second) == 0

    @pytest.mark.django_db
    def test_code_invalidated_after_max_wrong_attempts(self, session_client, create_user, mock_email_tasks):
        """After MAX_VERIFY_ATTEMPTS wrong codes the issued code no longer verifies."""
        code = _generate_code(session_client, mock_email_tasks)
        url = reverse("user-email-update")

        for _ in range(MagicCodeProvider.MAX_VERIFY_ATTEMPTS):
            response = session_client.patch(url, {"email": NEW_EMAIL, "code": _wrong_code(code)}, format="json")
            assert response.status_code == status.HTTP_400_BAD_REQUEST

        response = session_client.patch(url, {"email": NEW_EMAIL, "code": code}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        create_user.refresh_from_db()
        assert create_user.email != NEW_EMAIL

    @pytest.mark.django_db
    def test_the_notices_can_tell_which_account_changed(self, session_client, create_user, mock_email_tasks):
        code = _generate_code(session_client, mock_email_tasks)
        old_email = create_user.email

        with patch("plane.app.views.user.base.send_email_update_confirmation.delay") as notify:
            response = session_client.patch(
                reverse("user-email-update"), {"email": NEW_EMAIL, "code": code}, format="json"
            )

        assert response.status_code == status.HTTP_200_OK
        (new, event_id), (old, same_event_id) = (call.args for call in notify.call_args_list)
        assert (new, old, event_id) == (NEW_EMAIL, old_email, same_event_id)
        key = email_change_account_key(event_id)
        assert cache.get(key) == str(create_user.id)
        # Longer than the notices are tried.
        assert cache.ttl(key) > sum(LONG_RETRY_DELAYS)

    @pytest.mark.django_db
    def test_correct_code_accepted_on_last_attempt(self, session_client, create_user, mock_email_tasks):
        """A correct code on the MAX-th attempt still updates the email."""
        code = _generate_code(session_client, mock_email_tasks)
        url = reverse("user-email-update")

        for _ in range(MagicCodeProvider.MAX_VERIFY_ATTEMPTS - 1):
            session_client.patch(url, {"email": NEW_EMAIL, "code": _wrong_code(code)}, format="json")

        response = session_client.patch(url, {"email": NEW_EMAIL, "code": code}, format="json")
        assert response.status_code == status.HTTP_200_OK
        create_user.refresh_from_db()
        assert create_user.email == NEW_EMAIL
        # The code was mailed to the new address, so confirming it proves that address
        assert create_user.is_email_verified is True

    @pytest.mark.django_db
    def test_an_email_change_ends_every_session(self, session_client, create_user, mock_email_tasks):
        """No session signed in before the change outlives it."""
        from plane.db.models import Session
        from plane.ext.auth.sessions import mint_app_session

        other_sessions = [mint_app_session(create_user), mint_app_session(create_user)]
        code = _generate_code(session_client, mock_email_tasks)

        response = session_client.patch(reverse("user-email-update"), {"email": NEW_EMAIL, "code": code}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert not Session.objects.filter(session_key__in=other_sessions).exists()

    @pytest.mark.django_db
    def test_correct_code_rejected_once_attempts_exhausted(self, session_client, create_user, mock_email_tasks):
        """Attempts are counted before the code is compared, so a used-up budget rejects even the correct code."""
        code = _generate_code(session_client, mock_email_tasks)
        cache.set(
            f"magic_email_update_{create_user.id}_{NEW_EMAIL}:verify_attempts",
            MagicCodeProvider.MAX_VERIFY_ATTEMPTS,
            timeout=600,
        )

        response = session_client.patch(reverse("user-email-update"), {"email": NEW_EMAIL, "code": code}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        create_user.refresh_from_db()
        assert create_user.email != NEW_EMAIL

    @pytest.mark.django_db
    def test_code_invalidated_after_attempt_is_counted_is_not_compared(
        self, session_client, create_user, mock_email_tasks
    ):
        """The code is read after the attempt is counted, so a concurrent invalidation is honoured."""
        code = _generate_code(session_client, mock_email_tasks)
        code_key = f"magic_email_update_{create_user.id}_{NEW_EMAIL}"
        real_incr = cache.incr

        def incr_then_invalidate(key, *args, **kwargs):
            value = real_incr(key, *args, **kwargs)
            if key == f"{code_key}:verify_attempts":
                # A concurrent request reaches the cap and deletes the code and its counter.
                cache.delete_many([code_key, key])
            return value

        with patch.object(cache, "incr", side_effect=incr_then_invalidate):
            response = session_client.patch(
                reverse("user-email-update"), {"email": NEW_EMAIL, "code": code}, format="json"
            )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        create_user.refresh_from_db()
        assert create_user.email != NEW_EMAIL

    @pytest.mark.django_db
    def test_update_email_throttled(self, session_client, create_user):
        """Code verification from one IP is limited by AuthenticationThrottle."""
        url = reverse("user-email-update")
        with patch.object(AuthenticationThrottle, "rate", "1/minute"):
            response = session_client.patch(url, {"email": NEW_EMAIL, "code": "100000"}, format="json")
            assert response.status_code != status.HTTP_429_TOO_MANY_REQUESTS

            response = session_client.patch(url, {"email": NEW_EMAIL, "code": "100000"}, format="json")
            assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    @pytest.mark.django_db
    def test_generate_code_throttled(self, session_client, create_user, mock_email_tasks):
        """Code generation from one IP is limited by AuthenticationThrottle as well."""
        url = reverse("user-email-verify-code")
        with patch.object(AuthenticationThrottle, "rate", "1/minute"):
            response = session_client.post(url, {"email": NEW_EMAIL}, format="json")
            assert response.status_code == status.HTTP_200_OK

            response = session_client.post(url, {"email": NEW_EMAIL}, format="json")
            assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    @pytest.mark.django_db
    def test_generate_code_capped_per_target_email(self, mock_email_tasks):
        """Codes issued for one address are capped across accounts, independent of request throttles."""
        url = reverse("user-email-verify-code")

        def request_from_new_account(index):
            _clear_request_throttles()
            client = APIClient()
            user = User.objects.create(username=f"requester{index}", email=f"requester{index}@plane.so")
            client.force_authenticate(user=user)
            return client.post(url, {"email": NEW_EMAIL}, format="json")

        for index in range(CODES_PER_TARGET):
            assert request_from_new_account(index).status_code == status.HTTP_200_OK

        response = request_from_new_account(CODES_PER_TARGET)
        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert mock_email_tasks.call_count == CODES_PER_TARGET
