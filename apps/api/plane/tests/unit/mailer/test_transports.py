# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import smtplib
import socket
import threading
import time
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ConnectionClosedError, ConnectTimeoutError, ReadTimeoutError
from django.test import override_settings

from plane.mailer.exceptions import (
    MailAcceptanceUnknownError,
    MailConfigurationError,
    MailPermanentError,
    MailRetryableError,
    MailServerSilentError,
)
from plane.mailer.transports.ses import SESAPITransport
from plane.mailer.transports.smtp import SMTPTransport, _connect_pinned, _smtp_client
from plane.utils.ip_address import HostnameResolutionError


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
        ("login", TimeoutError("timed out"), MailServerSilentError),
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


@pytest.mark.unit
def test_a_connect_timeout_to_ses_is_a_silent_server(monkeypatch):
    client = MagicMock()
    client.send_email.side_effect = ConnectTimeoutError(endpoint_url="https://email.example.com")
    monkeypatch.setattr("plane.mailer.transports.ses._client", lambda: client)

    with pytest.raises(MailServerSilentError):
        SESAPITransport().send(_message())


@pytest.fixture
def smtp_listener():
    """A local port for the real SMTP client. ``behaviour`` gets each accepted connection."""
    listener = socket.create_server(("127.0.0.1", 0))
    connections = []

    def serve(behaviour):
        def run():
            connection, _peer = listener.accept()
            connections.append(connection)
            behaviour(connection)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return listener.getsockname()[1]

    yield serve
    for connection in connections:
        connection.close()
    listener.close()


def _greets_then_is_silent(connection):
    connection.sendall(b"220 mail.example.com\r\n")


def _answers_that_it_is_busy(connection):
    connection.sendall(b"421 busy\r\n")


@pytest.mark.unit
@pytest.mark.parametrize(
    "behaviour,silent",
    [
        pytest.param(lambda connection: None, True, id="no-greeting"),
        pytest.param(_greets_then_is_silent, True, id="no-answer-to-ehlo"),
        pytest.param(lambda connection: connection.close(), False, id="closes"),
        pytest.param(_answers_that_it_is_busy, False, id="busy"),
    ],
)
def test_a_silent_smtp_server_is_told_from_one_that_answers(smtp_listener, behaviour, silent):
    port = smtp_listener(behaviour)
    with (
        override_settings(
            EMAIL_PROVIDER="smtp",
            EMAIL_SMTP_TIMEOUT_SECONDS=0.3,
            SMTP_ALLOWED_HOSTS=["localhost"],
            SMTP_ALLOWED_IPS=[],
            SMTP_ALLOWED_PORTS={port},
        ),
        patch("plane.mailer.transports.smtp.resolve_and_validate", return_value=["127.0.0.1"]),
        patch(
            "plane.mailer.transports.smtp.get_email_configuration",
            return_value=("localhost", "", "", port, "0", "0", "sender@example.com"),
        ),
        pytest.raises(MailRetryableError) as raised,
    ):
        SMTPTransport().send(_message())

    assert (type(raised.value) is MailServerSilentError) is silent


@pytest.mark.unit
def test_one_silent_address_of_several_is_remembered():
    sockets = [MagicMock(), MagicMock()]
    sockets[0].connect.side_effect = TimeoutError("timed out")
    sockets[1].connect.side_effect = ConnectionRefusedError("refused")
    with (
        patch("plane.mailer.transports.smtp.socket.socket", side_effect=sockets),
        pytest.raises(OSError) as raised,
    ):
        _connect_pinned(["192.0.2.1", "192.0.2.2"], 25, 1)

    assert isinstance(raised.value.__cause__, TimeoutError)


@pytest.mark.unit
@pytest.mark.parametrize("seconds,expected", [(0.1, MailRetryableError), (12, MailServerSilentError)])
@override_settings(SMTP_ALLOWED_PORTS={587}, SMTP_ALLOWED_HOSTS=[], SMTP_ALLOWED_IPS=[])
def test_a_slow_name_server_holds_a_process_like_a_silent_mail_server(seconds, expected):
    with (
        patch("plane.mailer.transports.smtp.monotonic", side_effect=[100, 100 + seconds]),
        patch("plane.mailer.transports.smtp.resolve_and_validate", side_effect=HostnameResolutionError("no answer")),
        pytest.raises(MailRetryableError) as raised,
    ):
        _smtp_client("smtp.example.com", 587, timeout=5, ssl_enabled=False)

    assert type(raised.value) is expected


class _SilentAfter:
    """Answers like a mail server until it has read ``command``, then says nothing more."""

    def __init__(self, command):
        self.command = command
        self.received = []

    def __call__(self, connection):
        connection.sendall(b"220 mail.example.com\r\n")
        in_message = False
        with connection.makefile("rb") as lines:
            for raw in lines:
                line = raw.strip().decode()
                self.received.append(line)
                if (in_message and line == "." and self.command == ".") or (
                    not in_message and line.upper().startswith(self.command)
                ):
                    return
                if in_message:
                    continue
                in_message = line.upper() == "DATA"
                connection.sendall(b"354 go ahead\r\n" if in_message else b"250 ok\r\n")


@pytest.mark.unit
@pytest.mark.parametrize("command", ["MAIL", "RCPT", "DATA", "."])
def test_a_server_that_falls_silent_during_the_message_leaves_acceptance_unknown(smtp_listener, command):
    """Trying again could send the message twice."""
    server = _SilentAfter(command)
    port = smtp_listener(server)
    with (
        override_settings(
            EMAIL_PROVIDER="smtp",
            EMAIL_SMTP_TIMEOUT_SECONDS=0.3,
            SMTP_ALLOWED_HOSTS=["localhost"],
            SMTP_ALLOWED_IPS=[],
            SMTP_ALLOWED_PORTS={port},
        ),
        patch("plane.mailer.transports.smtp.resolve_and_validate", return_value=["127.0.0.1"]),
        patch(
            "plane.mailer.transports.smtp.get_email_configuration",
            return_value=("localhost", "", "", port, "0", "0", "sender@example.com"),
        ),
        pytest.raises(MailAcceptanceUnknownError),
    ):
        SMTPTransport().send(_message())

    assert server.received[-1].upper().startswith(command)
