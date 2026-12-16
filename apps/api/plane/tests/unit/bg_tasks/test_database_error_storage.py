# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A database error's row values are not stored in a column users can read.

The export history's ``reason`` and the notification log's ``last_error``
keep the failure for the people who look at them later. A NOT NULL
violation's DETAIL quotes the rejected users row, password hash included, so
both keep the error's type, constraint and table only.
"""

import uuid
from unittest.mock import patch

import pytest
from django.db import IntegrityError, transaction

from plane.bgtasks.email_notification_task import abandon_notifications, record_failed_attempt
from plane.bgtasks.export_task import issue_export_task
from plane.db.models import EmailNotificationLog, ExporterHistory, Project, User

pytestmark = pytest.mark.unit

EMAIL = "stored-row@example.com"


@pytest.fixture
def user(db):
    user = User.objects.create(email=EMAIL, username=uuid.uuid4().hex)
    user.set_password("a-password-that-is-hashed")
    user.save()
    return user


@pytest.fixture
def violate(user):
    """Raise a real NOT NULL violation whose DETAIL quotes the user row."""

    def raise_violation(*args, **kwargs):
        with transaction.atomic():
            User.objects.filter(pk=user.pk).update(last_login_uagent=None)

    return raise_violation


def _assert_no_row(text, user):
    assert "IntegrityError" in text
    assert user.password[:40] not in text
    assert EMAIL not in text
    assert "DETAIL" not in text
    assert "Failing row" not in text


def test_a_failed_export_stores_no_row(workspace, user, violate):
    project = Project.objects.create(name="Export", identifier="EXR", workspace=workspace, created_by=user)
    exporter = ExporterHistory.objects.create(
        workspace=workspace, project=[project.id], initiated_by=user, provider="json", type="issue_exports"
    )

    with patch("plane.bgtasks.export_task.upload_to_s3", side_effect=violate):
        issue_export_task(
            provider="json",
            workspace_id=workspace.id,
            project_ids=[str(project.id)],
            token_id=exporter.token,
            multiple=False,
            slug=workspace.slug,
        )

    exporter.refresh_from_db()
    assert exporter.status == "failed"
    _assert_no_row(exporter.reason, user)


@pytest.mark.parametrize("record", [record_failed_attempt, abandon_notifications])
def test_a_failed_notification_stores_no_row(user, violate, record):
    row = EmailNotificationLog.objects.create(receiver=user, triggered_by=user, entity_name="issue", entity="issue")
    with pytest.raises(IntegrityError) as caught:
        violate()

    record([row.id], caught.value)

    row.refresh_from_db()
    assert row.last_error.startswith("IntegrityError: ")
    _assert_no_row(row.last_error, user)
