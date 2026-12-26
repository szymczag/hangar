# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Requests after a restart of the database do not fail one after the other."""

import threading
import time

import pytest
from django.db import connection

from plane.utils.pooled_postgresql.base import DatabaseWrapper

ALIAS = "pooled-test"


@pytest.fixture
def connect(transactional_db):
    """Return a function that opens one more connection of the same pool."""
    settings = connection.settings_dict
    pool = {"min_size": 1, "max_size": 6, "timeout": 10, "reconnect_timeout": 5}
    options = {**settings["OPTIONS"], "application_name": ALIAS, "pool": pool}
    settings = {**settings, "CONN_MAX_AGE": 0, "CONN_HEALTH_CHECKS": False, "OPTIONS": options}

    yield lambda: DatabaseWrapper(settings, ALIAS)

    DatabaseWrapper(settings, ALIAS).close_pool()
    DatabaseWrapper._drained_at.pop(ALIAS, None)


def _query(wrapper):
    with wrapper.cursor() as cursor:
        cursor.execute("SELECT 1")
        return cursor.fetchone()[0]


def _in_threads(count, work):
    # Django ties a connection to its thread, as each request has one.
    results = []

    def run():
        try:
            results.append(work())
        except Exception as error:
            results.append(error)

    threads = [threading.Thread(target=run) for _ in range(count)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    return results


def _fill_and_break_the_pool(connect):
    together = threading.Barrier(6, timeout=20)

    def hold_one():
        wrapper = connect()
        value = _query(wrapper)
        together.wait()
        wrapper.close()
        return value

    assert _in_threads(6, hold_one) == [1] * 6
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE application_name = %s", [ALIAS]
        )
        assert cursor.fetchone()[0] == 6


def _request(connect):
    wrapper = connect()
    try:
        return _query(wrapper)
    finally:
        wrapper.close()


@pytest.mark.unit
def test_requests_one_at_a_time_after_a_restart_all_succeed_at_once(connect):
    _fill_and_break_the_pool(connect)

    started = time.monotonic()
    assert [_request(connect) for _ in range(8)] == [1] * 8

    # The pool alone waits at least a second after each broken connection.
    assert time.monotonic() - started < 1


@pytest.mark.unit
def test_many_requests_at_once_replace_the_connections_once(connect, monkeypatch):
    _fill_and_break_the_pool(connect)
    pool, drains = connect().pool, []
    drain = pool.drain
    monkeypatch.setattr(pool, "drain", lambda: (drains.append(1), drain()))

    assert _in_threads(20, lambda: _request(connect)) == [1] * 20

    assert len(drains) == 1
    assert pool.get_stats()["pool_size"] <= 6


@pytest.mark.unit
def test_a_healthy_pool_is_left_alone(connect, monkeypatch):
    _request(connect)
    pool = connect().pool
    monkeypatch.setattr(pool, "drain", lambda: pytest.fail("drained"))
    opened = pool.get_stats()["connections_num"]

    assert [_request(connect) for _ in range(5)] == [1] * 5
    assert pool.get_stats()["connections_num"] == opened
