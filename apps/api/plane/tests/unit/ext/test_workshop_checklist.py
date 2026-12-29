# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from plane.ext.services.workshop_checklist import WorkshopDays, target_date_for, workshop_days_between

WARSAW = ZoneInfo("Europe/Warsaw")
EARLY = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _days(starts_at, ends_at=None, *, zone=WARSAW, now=EARLY):
    return workshop_days_between(starts_at, ends_at or starts_at.replace(hour=23, minute=45), zone, now=now)


def test_target_date_is_none_while_the_workshop_has_no_date():
    assert target_date_for(None, -7) is None


def test_before_counts_from_the_first_day_and_after_from_the_last():
    days = WorkshopDays(first=date(2026, 5, 10), last=date(2026, 5, 12), today=date(2026, 1, 1))

    assert target_date_for(days, -7) == date(2026, 5, 3)
    assert target_date_for(days, 0) == date(2026, 5, 10)
    assert target_date_for(days, 1) == date(2026, 5, 13)


def test_the_days_are_local_ones_not_utc_s():
    """A workshop at 23:30 UTC has already started tomorrow in Warsaw."""
    starts_at = datetime(2026, 10, 15, 23, 30, tzinfo=timezone.utc)
    ends_at = datetime(2026, 10, 16, 2, 0, tzinfo=timezone.utc)

    assert _days(starts_at, ends_at)[:2] == (date(2026, 10, 16), date(2026, 10, 16))
    assert _days(starts_at, ends_at, zone=ZoneInfo("UTC"))[:2] == (date(2026, 10, 15), date(2026, 10, 16))


def test_today_is_read_in_the_same_zone_as_the_workshop():
    starts_at = datetime(2026, 10, 20, 9, 0, tzinfo=timezone.utc)
    now = datetime(2026, 10, 15, 22, 30, tzinfo=timezone.utc)

    assert _days(starts_at, now=now).today == date(2026, 10, 16)
    assert _days(starts_at, now=now, zone=ZoneInfo("UTC")).today == date(2026, 10, 15)


@pytest.mark.parametrize(
    ("ends_at", "last"),
    [
        (datetime(2026, 5, 13, 0, 0, tzinfo=WARSAW), date(2026, 5, 12)),
        (datetime(2026, 5, 13, 0, 1, tzinfo=WARSAW), date(2026, 5, 13)),
        # 00:00 in Warsaw on both sides of the change to summer time.
        (datetime(2026, 3, 29, 0, 0, tzinfo=WARSAW), date(2026, 3, 28)),
        (datetime(2026, 3, 30, 0, 0, tzinfo=WARSAW), date(2026, 3, 29)),
    ],
)
def test_a_session_ending_at_midnight_belongs_to_the_day_before(ends_at, last):
    starts_at = datetime(2026, 3, 1, 9, 0, tzinfo=WARSAW)

    assert _days(starts_at, ends_at).last == last


def test_offsets_cross_a_daylight_saving_boundary_by_calendar_days():
    """Europe/Warsaw leaves summer time on 2026-10-25.

    Counting in fixed 24-hour steps would land a seven-day offset on the 26th,
    because one of those days is 25 hours long. People count days on a calendar,
    so the offset does too.
    """
    before = _days(datetime(2026, 11, 1, 10, 0, tzinfo=WARSAW), datetime(2026, 11, 1, 12, 0, tzinfo=WARSAW))
    after = _days(datetime(2026, 10, 24, 10, 0, tzinfo=WARSAW), datetime(2026, 10, 24, 12, 0, tzinfo=WARSAW))

    assert target_date_for(before, -7) == date(2026, 10, 25)
    assert target_date_for(before, -8) == date(2026, 10, 24)
    assert target_date_for(after, 2) == date(2026, 10, 26)


def test_a_workshop_late_in_the_year_rolls_into_the_next_one():
    days = WorkshopDays(first=date(2026, 12, 30), last=date(2026, 12, 30), today=date(2026, 1, 1))

    assert target_date_for(days, 5) == date(2027, 1, 4)


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 5, 3), date(2026, 5, 3)),  # its own day
        (date(2026, 5, 4), date(2026, 5, 4)),  # passed: due today
        (date(2026, 5, 11), date(2026, 5, 11)),  # during the workshop
        (date(2026, 5, 12), date(2026, 5, 12)),  # on its last day
        (date(2026, 5, 13), date(2026, 5, 3)),  # the workshop is over: the real day
    ],
)
def test_a_day_that_has_passed_becomes_today_until_the_workshop_is_over(today, expected):
    days = WorkshopDays(first=date(2026, 5, 10), last=date(2026, 5, 12), today=today)

    assert target_date_for(days, -7) == expected


def test_a_task_after_a_workshop_that_is_over_keeps_its_day():
    days = WorkshopDays(first=date(2026, 5, 10), last=date(2026, 5, 12), today=date(2026, 6, 1))

    assert target_date_for(days, 1) == date(2026, 5, 13)
