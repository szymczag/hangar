# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta, timezone as dt_timezone
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

from django.core.exceptions import ObjectDoesNotExist
from django.core.cache import cache
from django.db import close_old_connections

from plane.db.models import ProjectMember
from plane.ext.capacity.crypto import decrypt_value
from plane.ext.capacity.liveness import (
    MAX_BUFFER_AFTER_MINUTES,
    MAX_BUFFER_BEFORE_MINUTES,
    occupying_schedule_q,
    occupying_session_q,
)
from plane.ext.capacity.workload import session_workload
from plane.ext.capacity.training_events import training_events, training_workload
from plane.ext.capacity.timezones import trainer_timezone
from plane.ext.capacity.cache import (
    BUSY_CACHE_TTL_SECONDS,
    STALE_BUSY_CACHE_TTL_SECONDS,
    register_busy_cache_key,
)
from plane.ext.capacity.google import GoogleCalendarClient, GoogleCalendarError
from plane.ext.models import TrainerProfile, WorkshopPlanHold, WorkshopSchedule, WorkshopSession
from plane.license.utils.instance_value import get_configuration_value
from plane.utils.database_connections import release_database_connections

DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
GOOGLE_CACHE_WINDOW_MINUTES = 15


def _merge(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _intersections(left, right):
    result = []
    for left_start, left_end in left:
        for right_start, right_end in right:
            start, end = max(left_start, right_start), min(left_end, right_end)
            if start < end:
                result.append((start, end))
    return _merge(result)


def _minutes(intervals):
    return int(sum((end - start).total_seconds() for start, end in _merge(intervals)) // 60)


def _subtract(intervals, blockers):
    remaining = []
    merged_blockers = _merge(blockers)
    for interval_start, interval_end in _merge(intervals):
        cursor = interval_start
        for blocker_start, blocker_end in merged_blockers:
            if blocker_end <= cursor or blocker_start >= interval_end:
                continue
            if cursor < blocker_start:
                remaining.append((cursor, min(blocker_start, interval_end)))
            cursor = max(cursor, blocker_end)
            if cursor >= interval_end:
                break
        if cursor < interval_end:
            remaining.append((cursor, interval_end))
    return remaining


def _working_intervals(trainer, start, end):
    zone = ZoneInfo(trainer_timezone(trainer)[0])
    local_date = start.astimezone(zone).date()
    last_date = (end - timedelta(microseconds=1)).astimezone(zone).date()
    result = []
    while local_date <= last_date:
        values = trainer.weekly_schedule.get(DAY_KEYS[local_date.weekday()], [])
        for value in values:
            local_start = datetime.combine(local_date, time.fromisoformat(value["start"]), tzinfo=zone)
            local_end = datetime.combine(local_date, time.fromisoformat(value["end"]), tzinfo=zone)
            interval = (
                max(start, local_start.astimezone(dt_timezone.utc)),
                min(end, local_end.astimezone(dt_timezone.utc)),
            )
            if interval[0] < interval[1]:
                result.append(interval)
        local_date += timedelta(days=1)
    return _merge(result)


def _google_client():
    client_id, client_secret = get_configuration_value(
        [
            {"key": "GOOGLE_CLIENT_ID", "default": ""},
            {"key": "GOOGLE_CLIENT_SECRET", "default": ""},
        ]
    )
    if not client_id or not client_secret:
        raise GoogleCalendarError("not_configured")
    return GoogleCalendarClient(client_id=client_id, client_secret=client_secret)


logger = logging.getLogger(__name__)


def _google_busy(trainer, start, end, *, force=False):
    try:
        selection = trainer.calendar_selection
    except ObjectDoesNotExist:
        return [], "not_connected", "not_connected"
    credential = selection.credential
    if credential.status != credential.Status.CONNECTED:
        return [], credential.status, "reauthentication_required"
    normalized_start = start.replace(
        minute=(start.minute // GOOGLE_CACHE_WINDOW_MINUTES) * GOOGLE_CACHE_WINDOW_MINUTES,
        second=0,
        microsecond=0,
    )
    normalized_end = end.replace(second=0, microsecond=0)
    if normalized_end < end or normalized_end.minute % GOOGLE_CACHE_WINDOW_MINUTES:
        normalized_end += timedelta(
            minutes=GOOGLE_CACHE_WINDOW_MINUTES - normalized_end.minute % GOOGLE_CACHE_WINDOW_MINUTES
        )
    cache_key = (
        f"gcal:busy:{trainer.id}:{selection.revision}:{normalized_start.isoformat()}:{normalized_end.isoformat()}"
    )
    cached = cache.get(cache_key)
    if not force and isinstance(cached, list):
        cached_intervals = [(datetime.fromisoformat(item[0]), datetime.fromisoformat(item[1])) for item in cached]
        return _intersections(cached_intervals, [(start, end)]), "connected", "fresh"
    stale_cache_key = cache_key.replace("gcal:busy:", "gcal:busy-stale:", 1)
    try:
        calendar_ids = [
            decrypt_value(value, credential.encryption_key_id) for value in selection.encrypted_calendar_ids
        ]
        if not calendar_ids:
            return [], "no_calendars_selected", "not_connected"
        client = _google_client()
        if not credential.timezone_checked_at or credential.timezone_checked_at < datetime.now(
            dt_timezone.utc
        ) - timedelta(hours=24):
            client.list_calendars(credential)
        payload = client.freebusy(
            credential,
            calendar_ids,
            time_min=normalized_start.isoformat().replace("+00:00", "Z"),
            time_max=normalized_end.isoformat().replace("+00:00", "Z"),
        )
        intervals = _merge(
            (
                datetime.fromisoformat(item["start"].replace("Z", "+00:00")),
                datetime.fromisoformat(item["end"].replace("Z", "+00:00")),
            )
            for item in payload
            if isinstance(item, dict) and item.get("start") and item.get("end")
        )
        cache.set(
            cache_key,
            [(a.isoformat(), b.isoformat()) for a, b in intervals],
            BUSY_CACHE_TTL_SECONDS,
        )
        cache.set(
            stale_cache_key,
            [(a.isoformat(), b.isoformat()) for a, b in intervals],
            STALE_BUSY_CACHE_TTL_SECONDS,
        )
        register_busy_cache_key(selection.id, cache_key)
        register_busy_cache_key(selection.id, stale_cache_key)
        return _intersections(intervals, [(start, end)]), "connected", "fresh"
    except (GoogleCalendarError, ValueError) as exc:
        stale = cache.get(stale_cache_key)
        if isinstance(stale, list):
            stale_intervals = [(datetime.fromisoformat(item[0]), datetime.fromisoformat(item[1])) for item in stale]
            return _intersections(stale_intervals, [(start, end)]), "connected", "stale"
        error_code = getattr(exc, "code", "provider_unavailable")
        return [], error_code, error_code
    except Exception as exc:  # noqa: BLE001 - see below; only the type is logged
        # A defect in this module must not take the ledger down with it.
        #
        # The rule this subsystem is built on runs the other way: a read that
        # failed has to read as unverified, which blocks a booking rather than
        # permitting one. `booking_preflight` refuses anything that is not
        # `fresh`, so an unexpected failure here costs a refused booking and a
        # marked row -- never a trainer who looks free because the code broke.
        #
        # Deliberately no stale fallback: a known provider failure is a state we
        # understand and can serve the last answer for, and this is not.
        # Logged at error, by type only, so it is visible rather than absorbed.
        logger.error("Google availability read failed with %s", type(exc).__name__)
        return [], "provider_error", "provider_error"


def _load_google_busy(trainer, start, end):
    close_old_connections()
    try:
        return _google_busy(trainer, start, end)
    finally:
        close_old_connections()


def _load_training_events(trainer, start, end):
    close_old_connections()
    try:
        return training_events(trainer, start, end)
    finally:
        close_old_connections()


def _workshops(workspace_id, trainer_ids, start, end):
    sessions = (
        WorkshopSession.objects.filter(
            occupying_session_q(datetime.now(dt_timezone.utc)),
            schedule__workspace_id=workspace_id,
            trainers__id__in=trainer_ids,
            starts_at__lt=end + timedelta(minutes=MAX_BUFFER_BEFORE_MINUTES),
            ends_at__gt=start - timedelta(minutes=MAX_BUFFER_AFTER_MINUTES),
        )
        .select_related("schedule__issue", "schedule__project")
        .prefetch_related("trainers")
        .distinct()
    )
    result = {trainer_id: [] for trainer_id in trainer_ids}
    for session in sessions:
        schedule = session.schedule
        block_start = session.starts_at - timedelta(minutes=session.preparation_minutes + session.travel_before_minutes)
        block_end = session.ends_at + timedelta(minutes=session.travel_after_minutes)
        for trainer in session.trainers.all():
            if trainer.id in result:
                clipped_start, clipped_end = max(block_start, start), min(block_end, end)
                if clipped_start < clipped_end:
                    result[trainer.id].append((clipped_start, clipped_end, schedule))

    # This compatibility path covers a rolling deployment before the data
    # migration has backfilled an existing schedule.
    legacy_schedules = (
        WorkshopSchedule.objects.filter(
            occupying_schedule_q(datetime.now(dt_timezone.utc)),
            workspace_id=workspace_id,
            issue__issue_assignee__assignee_id__in=trainer_ids,
            starts_at__lt=end + timedelta(days=2),
            ends_at__gt=start - timedelta(days=1),
        )
        .filter(sessions__isnull=True)
        .select_related("issue", "project")
        .prefetch_related("issue__issue_assignee")
        .distinct()
    )
    for schedule in legacy_schedules:
        block_start = schedule.starts_at - timedelta(
            minutes=schedule.preparation_minutes + schedule.travel_before_minutes
        )
        block_end = schedule.ends_at + timedelta(minutes=schedule.travel_after_minutes)
        for assignment in schedule.issue.issue_assignee.all():
            if assignment.assignee_id in result:
                clipped_start, clipped_end = max(block_start, start), min(block_end, end)
                if clipped_start < clipped_end:
                    result[assignment.assignee_id].append((clipped_start, clipped_end, schedule))
    return result


def _holds(workspace_id, trainer_ids, start, end):
    holds = WorkshopPlanHold.objects.filter(
        workspace_id=workspace_id,
        trainer_id__in=trainer_ids,
        status=WorkshopPlanHold.Status.ACTIVE,
        expires_at__gt=datetime.now(dt_timezone.utc),
        blocked_starts_at__lt=end,
        blocked_ends_at__gt=start,
    )
    result = {trainer_id: [] for trainer_id in trainer_ids}
    for hold in holds:
        clipped_start, clipped_end = max(hold.blocked_starts_at, start), min(hold.blocked_ends_at, end)
        if clipped_start < clipped_end:
            result[hold.trainer_id].append((clipped_start, clipped_end))
    return result


def _serialize_interval(start, end, kind, **extra):
    return {"start": start.isoformat(), "end": end.isoformat(), "kind": kind, **extra}


def _recorded_titles(workspace_id, trainer_ids, start, end):
    """Titles for recognized training, read from the record rather than Google.

    The live path deliberately never asks Google for event summaries, so that no
    title can reach its five-minute cache or any of its responses. The sweep
    does ask, for events that already matched a rule, and stores them encrypted.

    Joining on `event_key` is what lets the ledger name a training without
    widening the live read: the key the live path computes and the key the sweep
    stored are the same HMAC, by construction. A window the sweep has not
    reached simply yields nothing, and the interval keeps its generic label.
    """
    from plane.ext.capacity.crypto import decrypt_value
    from plane.ext.models import TrainingEventOccurrence

    rows = (
        TrainingEventOccurrence.objects.filter(
            workspace_id=workspace_id,
            trainer_id__in=trainer_ids,
            state=TrainingEventOccurrence.State.ACTIVE,
            starts_at__lt=end,
            ends_at__gt=start,
        )
        .exclude(encrypted_summary="")
        .values_list("trainer_id", "event_key", "encrypted_summary", "encryption_key_id")
    )

    titles = {}
    for trainer_id, event_key, encrypted, key_id in rows:
        try:
            titles[(trainer_id, event_key)] = decrypt_value(encrypted, key_id)
        except Exception:  # noqa: BLE001 - an unreadable title is not worth failing a ledger over
            continue
    return titles


def calculate_workspace_capacity(*, workspace, viewer, start, end, trainer_ids=None, may_read_titles=False):
    trainers = (
        TrainerProfile.objects.filter(workspace=workspace, status=TrainerProfile.Status.ACTIVE)
        .select_related("user")
        .prefetch_related("calendar_selection__credential")
        # Ordered because this list is read by people. `TrainerProfile` declares
        # no ordering, so without this PostgreSQL returns whatever it likes and
        # the capacity ledger can put a trainer in a different row on every load
        # -- which is unreadable for a coordinator scanning a roster, and was
        # found because two baselines photographing this list kept swapping.
        # By name, because that is the order someone looking for a person
        # expects; by id after it, so identical names still sort stably.
        .order_by("user__display_name", "id")
    )
    if trainer_ids:
        trainers = trainers.filter(user_id__in=trainer_ids)
    trainers = list(trainers[:25])
    workshop_map = _workshops(workspace.id, [trainer.user_id for trainer in trainers], start, end)
    workload_map = session_workload(workspace.id, [trainer.user_id for trainer in trainers], start, end)
    hold_map = _holds(workspace.id, [trainer.user_id for trainer in trainers], start, end)
    # Every thread below needs a connection of its own. A request that kept its
    # own while it waits for them could deadlock a connection pool.
    release_database_connections()
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(trainers)))) as executor:
        google_results = {
            trainer.id: result
            for trainer, result in zip(
                trainers,
                executor.map(lambda trainer: _load_google_busy(trainer, start, end), trainers),
            )
        }
        training_results = {
            trainer.id: result
            for trainer, result in zip(
                trainers, executor.map(lambda trainer: _load_training_events(trainer, start, end), trainers)
            )
        }
    visible_projects = set(
        ProjectMember.objects.filter(member=viewer, is_active=True).values_list("project_id", flat=True)
    )
    viewer_id = getattr(viewer, "id", None)
    titles = _recorded_titles(workspace.id, [trainer.user_id for trainer in trainers], start, end) if trainers else {}
    output = []
    for trainer in trainers:
        working = _working_intervals(trainer, start, end)
        google_busy, connection_status, availability_status = google_results[trainer.id]
        workshop_records = workshop_map.get(trainer.user_id, [])
        workshop_intervals = [(a, b) for a, b, _ in workshop_records]
        hold_intervals = hold_map.get(trainer.user_id, [])
        events, training_status = training_results[trainer.id]
        event_intervals = [
            (datetime.fromisoformat(item["start"]), datetime.fromisoformat(item["end"])) for item in events
        ]
        combined_busy = _merge([*google_busy, *workshop_intervals, *hold_intervals, *event_intervals])
        unavailable = _intersections(working, combined_busy)
        intervals = [_serialize_interval(a, b, "working") for a, b in working]
        intervals.extend(_serialize_interval(a, b, "google_busy") for a, b in google_busy)
        for event in events:
            # The title is shown only to somebody already entitled to it: a
            # workspace administrator, or the trainer looking at their own week.
            entitled = may_read_titles or viewer_id == trainer.user_id
            title = titles.get((trainer.user_id, event["key"])) if entitled else None
            intervals.append(
                _serialize_interval(
                    datetime.fromisoformat(event["start"]),
                    datetime.fromisoformat(event["end"]),
                    "google_training",
                    summary=title,
                )
            )
        for block_start, block_end, schedule in workshop_records:
            work_item = None
            if schedule.project_id in visible_projects:
                work_item = {
                    "id": str(schedule.issue_id),
                    "name": schedule.issue.name,
                    "project_id": str(schedule.project_id),
                }
            intervals.append(_serialize_interval(block_start, block_end, "workshop", work_item=work_item))
        intervals.extend(_serialize_interval(a, b, "workshop_hold") for a, b in hold_intervals)
        conflicts = []
        for block_start, block_end, schedule in workshop_records:
            for overlap_start, overlap_end in _intersections([(block_start, block_end)], google_busy):
                conflicts.append(
                    _serialize_interval(
                        overlap_start, overlap_end, "google_overlap", work_item_id=str(schedule.issue_id)
                    )
                )
            for outside_start, outside_end in _subtract([(block_start, block_end)], working):
                conflicts.append(
                    _serialize_interval(
                        outside_start, outside_end, "outside_working_hours", work_item_id=str(schedule.issue_id)
                    )
                )
        for index, first in enumerate(workshop_records):
            for second in workshop_records[index + 1 :]:
                for overlap_start, overlap_end in _intersections([(first[0], first[1])], [(second[0], second[1])]):
                    conflicts.append(
                        _serialize_interval(
                            overlap_start, overlap_end, "workshop_overlap", work_item_id=str(first[2].issue_id)
                        )
                    )
        working_minutes = _minutes(working)
        unavailable_minutes = _minutes(unavailable)
        output.append(
            {
                "trainer_id": str(trainer.user_id),
                "display_name": trainer.user.display_name,
                "timezone": trainer_timezone(trainer)[0],
                "timezone_source": trainer_timezone(trainer)[1],
                "connection_status": connection_status,
                "availability_status": availability_status
                if training_status in ("fresh", "not_configured")
                else "training_" + training_status,
                "training_status": training_status,
                "training_workload": training_workload(trainer, events, start, end),
                "workload": {
                    **workload_map[trainer.user_id],
                    "hold_count": len(hold_intervals),
                    "hold_minutes": _minutes(hold_intervals),
                },
                "working_minutes": working_minutes,
                "google_busy_minutes": _minutes(_intersections(working, google_busy)),
                "workshop_minutes": _minutes(_intersections(working, workshop_intervals)),
                "hold_minutes": _minutes(_intersections(working, hold_intervals)),
                "unavailable_minutes": unavailable_minutes,
                "available_minutes": max(0, working_minutes - unavailable_minutes),
                "intervals": sorted(intervals, key=lambda item: (item["start"], item["kind"])),
                "conflicts": sorted(conflicts, key=lambda item: item["start"]),
            }
        )
    return output
