# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import smtplib
import threading
import time
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ConnectionClosedError, ReadTimeoutError
from django.test import override_settings

from plane.mailer.exceptions import (
    MailAcceptanceUnknownError,
    MailConfigurationError,
    MailPermanentError,
    MailRetryableError,
)
from plane.mailer.transports.ses import SESAPITransport
from plane.mailer.transports.smtp import SMTPTransport


def _message():
    message = EmailMessage()
    message["From"] = "Hangar <hello@hangar.example.com>"
    message["To"] = "person@example.com"
    message["Subject"] = "Test"
    message.set_content("Body")
    return message


@pytest.mark.unit
@override_settings(
    EMAIL_SES_REGION="eu-central-1",
    EMAIL_SES_AWS_ACCESS_KEY_ID="",
    EMAIL_SES_AWS_SECRET_ACCESS_KEY="",
    EMAIL_SES_AWS_SESSION_TOKEN="",
)
def test_ses_api_uses_structured_configuration_and_returns_provider_id():
    client = MagicMock()
    client.send_email.return_value = {"MessageId": "ses-message-id"}
    with patch("plane.mailer.transports.ses._client", return_value=client):
        receipt = SESAPITransport().send(
            _message(),
            configuration_set="hangar-auth",
            message_tags={"outbox_id": "opaque", "mail_class": "account_access"},
        )

    request = client.send_email.call_args.kwargs
    assert request["ConfigurationSetName"] == "hangar-auth"
    assert {tag["Name"] for tag in request["EmailTags"]} == {"outbox_id", "mail_class"}
    assert receipt.provider_message_id == "ses-message-id"


@pytest.mark.unit
@pytest.mark.parametrize("error", [ReadTimeoutError, ConnectionClosedError])
@override_settings(
    EMAIL_SES_REGION="eu-central-1",
    EMAIL_SES_AWS_ACCESS_KEY_ID="",
    EMAIL_SES_AWS_SECRET_ACCESS_KEY="",
    EMAIL_SES_AWS_SESSION_TOKEN="",
)
def test_ses_api_lost_response_is_acceptance_unknown(error):
    client = MagicMock()
    client.send_email.side_effect = error(endpoint_url="https://email.eu-central-1.amazonaws.com")
    with patch("plane.mailer.transports.ses._client", return_value=client):
        with pytest.raises(MailAcceptanceUnknownError):
            SESAPITransport().send(_message())


@pytest.mark.unit
def test_ses_api_rejects_invalid_structured_tags_before_calling_aws():
    with patch("plane.mailer.transports.ses._client") as client:
        with pytest.raises(MailConfigurationError, match="tag"):
            SESAPITransport().send(_message(), message_tags={"unsafe tag": "value"})

    client.assert_not_called()


@pytest.mark.unit
@override_settings(EMAIL_PROVIDER="smtp", EMAIL_SMTP_TIMEOUT_SECONDS=5)
def test_generic_smtp_does_not_leak_ses_headers():
    client = MagicMock()
    client.send_message.return_value = {}
    with (
        patch(
            "plane.mailer.transports.smtp.get_email_configuration",
            return_value=("smtp.example.com", "user", "password", 587, "1", "0", "sender@example.com"),
        ),
        patch("plane.mailer.transports.smtp._smtp_client", return_value=client),
    ):
        message = _message()
        SMTPTransport().send(
            message,
            configuration_set="hangar-auth",
            message_tags={"outbox_id": "opaque"},
        )

    assert "X-SES-CONFIGURATION-SET" not in message
    assert "X-SES-MESSAGE-TAGS" not in message


ADDRESS = "person@example.com"


@pytest.mark.unit
@pytest.mark.parametrize(
    "command,error,expected",
    [
        ("login", smtplib.SMTPAuthenticationError(454, b"Temporary authentication failure"), MailRetryableError),
        ("login", smtplib.SMTPAuthenticationError(535, b"Bad credentials"), MailPermanentError),
        ("send_message", smtplib.SMTPSenderRefused(451, ADDRESS.encode(), "hello@example.com"), MailRetryableError),
        ("send_message", smtplib.SMTPSenderRefused(553, ADDRESS.encode(), "hello@example.com"), MailPermanentError),
        ("send_message", smtplib.SMTPRecipientsRefused({ADDRESS: (450, b"Greylisted")}), MailRetryableError),
        ("send_message", smtplib.SMTPRecipientsRefused({ADDRESS: (550, b"Unknown")}), MailPermanentError),
        ("send_message", smtplib.SMTPDataError(451, ADDRESS.encode()), MailRetryableError),
        ("send_message", smtplib.SMTPDataError(554, ADDRESS.encode()), MailPermanentError),
        ("send_message", smtplib.SMTPServerDisconnected("closed"), MailAcceptanceUnknownError),
        ("send_message", TimeoutError("timed out"), MailAcceptanceUnknownError),
        ("login", smtplib.SMTPServerDisconnected("closed"), MailRetryableError),
        ("login", TimeoutError("timed out"), MailRetryableError),
    ],
)
@override_settings(EMAIL_PROVIDER="smtp", EMAIL_SMTP_TIMEOUT_SECONDS=5)
def test_smtp_errors_are_classified_without_the_provider_answer(command, error, expected):
    client = MagicMock()
    client.send_message.return_value = {}
    getattr(client, command).side_effect = error
    with (
        patch(
            "plane.mailer.transports.smtp.get_email_configuration",
            return_value=("smtp.example.com", "user", "password", 587, "1", "0", "sender@example.com"),
        ),
        patch("plane.mailer.transports.smtp._smtp_client", return_value=client),
        pytest.raises(expected) as raised,
    ):
        SMTPTransport().send(_message())

    assert type(raised.value) is expected
    assert ADDRESS not in str(raised.value)
    assert (raised.value.__cause__, raised.value.__context__) == (None, None)


@pytest.fixture
def ses_endpoint(monkeypatch):
    """A local SES API: each received request takes the next answer, None closes the connection."""
    answers, received = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(self.rfile.read(int(self.headers["Content-Length"])))
            answer = answers.pop(0) if answers else (200, "")
            if answer == "slow":
                time.sleep(1)
            if answer in (None, "slow"):
                self.close_connection = True
                return
            status, code = answer
            body = b'{"MessageId": "ses-message-id"}' if status == 200 else b'{"message": "person@example.com"}'
            self.send_response(status)
            if code:
                self.send_header("x-amzn-ErrorType", code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    monkeypatch.setenv("AWS_ENDPOINT_URL_SESV2", f"http://127.0.0.1:{server.server_port}")
    # An operator's setting for other AWS clients must not bring the retries back.
    monkeypatch.setenv("AWS_MAX_ATTEMPTS", "5")
    with override_settings(
        EMAIL_SES_REGION="eu-central-1",
        EMAIL_SES_AWS_ACCESS_KEY_ID="key",
        EMAIL_SES_AWS_SECRET_ACCESS_KEY="secret",
        EMAIL_SES_AWS_SESSION_TOKEN="",
    ):
        yield answers, received
    server.shutdown()
    thread.join()
    server.server_close()


@pytest.mark.unit
@pytest.mark.parametrize(
    "answer,expected",
    [
        (None, MailAcceptanceUnknownError),
        ((500, "InternalFailure"), MailAcceptanceUnknownError),
        ((502, ""), MailAcceptanceUnknownError),
        ((504, ""), MailAcceptanceUnknownError),
        ((503, "ServiceUnavailable"), MailRetryableError),
        ((503, ""), MailRetryableError),
        ((408, "RequestTimeoutException"), MailRetryableError),
        ((429, "TooManyRequestsException"), MailRetryableError),
        ((400, "ThrottlingException"), MailRetryableError),
        ((400, "MessageRejected"), MailPermanentError),
    ],
)
def test_one_send_is_one_request_to_ses(ses_endpoint, answer, expected):
    answers, received = ses_endpoint
    answers.append(answer)

    with pytest.raises(expected) as raised:
        SESAPITransport().send(_message())

    assert len(received) == 1
    assert ADDRESS not in str(raised.value)
    assert (raised.value.__cause__, raised.value.__context__) == (None, None)


@pytest.mark.unit
def test_a_slow_ses_answer_is_acceptance_unknown(ses_endpoint, monkeypatch):
    answers, received = ses_endpoint
    monkeypatch.setattr("plane.mailer.transports.ses.READ_TIMEOUT_SECONDS", 0.2)
    answers.append("slow")

    with pytest.raises(MailAcceptanceUnknownError):
        SESAPITransport().send(_message())

    assert len(received) == 1


@pytest.mark.unit
def test_an_unreachable_ses_endpoint_can_be_tried_again(ses_endpoint, monkeypatch):
    monkeypatch.setenv("AWS_ENDPOINT_URL_SESV2", "http://127.0.0.1:1")

    with pytest.raises(MailRetryableError):
        SESAPITransport().send(_message())
