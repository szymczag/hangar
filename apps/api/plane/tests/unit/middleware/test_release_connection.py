# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A finished response does not keep the request's database connection."""

import pytest
from django.db import connection, transaction
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory

from plane.middleware.release_connection import ReleaseDatabaseConnectionMiddleware


def _query():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        return cursor.fetchone()[0]


def _respond(view):
    return ReleaseDatabaseConnectionMiddleware(view)(RequestFactory().get("/"))


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_a_ready_response_releases_the_connection():
    def view(request):
        body = str(_query())
        assert connection.connection is not None
        return HttpResponse(body)

    response = _respond(view)

    assert connection.connection is None
    assert response.content == b"1"


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_a_streaming_response_keeps_the_connection_it_may_still_read_from():
    def view(request):
        _query()
        return StreamingHttpResponse(str(_query()) for _ in range(2))

    response = _respond(view)

    assert connection.connection is not None
    assert b"".join(response.streaming_content) == b"11"


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_an_open_transaction_keeps_its_connection():
    with transaction.atomic():
        _respond(lambda request: HttpResponse(str(_query())))

        assert connection.connection is not None
        assert _query() == 1
