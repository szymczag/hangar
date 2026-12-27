# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import os
import logging
from datetime import timedelta

# Third party imports
from celery import Celery
from django.conf import settings
from kombu import Exchange, Queue
from pythonjsonlogger.json import JsonFormatter
from celery.signals import after_setup_logger, after_setup_task_logger
from celery.schedules import crontab, schedule

# Module imports
from plane.settings.redis import redis_instance
from plane.utils.db_error_redaction import TRACE_LOGGER, RedactDatabaseErrorFilter, install_database_error_redaction
from plane.utils.logging import RedactTaskArgumentsFilter, install_consumer_redaction, install_task_redaction

# Set the default Django settings module for the 'celery' program.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "plane.settings.production")

ri = redis_instance()


# Configurable metrics push interval (in minutes)
# Default: 360 (6 hours), set to 5 for development/testing
def _get_metrics_push_interval_minutes() -> int:
    raw = os.environ.get("METRICS_PUSH_INTERVAL_MINUTES", "360")
    try:
        value = int(raw)
        # Cap at 10,000,000 minutes to prevent timedelta(minutes=...) OverflowError
        # on arbitrarily large inputs while still allowing multi-year intervals.
        return value if 0 < value <= 10_000_000 else 360
    except (ValueError, OverflowError):
        return 360


METRICS_PUSH_INTERVAL_MINUTES = _get_metrics_push_interval_minutes()

app = Celery("plane")

# Using a string here means the worker will not have to
# pickle the object when using Windows.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Fork (FORK.md row 324): lets the log name the task whose worker process died.
app.Task.Request = "plane.utils.celery_request:Request"

# Producer tasks must be confirmed by RabbitMQ or fail back to their caller.
# Once an EmailOutbox row exists, the database dispatcher is the durable
# recovery path and no longer depends on a single broker publication.
app.conf.task_publish_retry = True
app.conf.task_publish_retry_policy = {
    "max_retries": 5,
    "interval_start": 0.2,
    "interval_step": 0.5,
    "interval_max": 2,
}
app.conf.broker_transport_options = {
    **(app.conf.broker_transport_options or {}),
    "confirm_publish": True,
}

# Fork (FORK.md row 321): tasks that wait for other people's servers ("external")
# or run for minutes ("bulk") have a worker of their own, so that activity,
# notifications and sign-in codes do not wait for them. That worker reads both
# queues in turn, so an export does not wait behind every webhook. The broker
# itself moves a message that waited for six hours to the default queue: this
# works without this code, so also after a rollback or without that worker, as
# long as the broker keeps its data. The Compose broker does, thanks to its fixed
# host name; 0.9.15 and older start it with empty queues (#778). The move also
# happens while the worker runs but is more than six hours behind; the default
# worker then does slow tasks again and what it runs can wait. The broker refuses
# a queue declared again with other arguments, and the queues outlive an upgrade,
# so do not change them; use another queue name instead.
SLOW_QUEUES = tuple(
    Queue(
        name,
        Exchange(name),
        routing_key=name,
        message_ttl=6 * 60 * 60,
        queue_arguments={"x-dead-letter-exchange": "", "x-dead-letter-routing-key": "celery"},
    )
    for name in ("external", "bulk")
)
SLOW_TASKS = {
    # Requests to other servers
    "plane.bgtasks.webhook_task.webhook_send_task": "external",
    "plane.bgtasks.work_item_link_task.crawl_work_item_link_title": "external",
    "plane.bgtasks.file_asset_task.download_oauth_avatar": "external",
    "plane.ext.tasks.sweep_training_calendar": "external",
    "plane.ext.tasks.sync_workshop_calendar_events": "external",
    # Exports, copies and scheduled deletes
    "plane.bgtasks.export_task.issue_export_task": "bulk",
    "plane.bgtasks.analytic_plot_export.analytic_export_task": "bulk",
    "plane.ext.tasks.copy_project_work_items": "bulk",
    "plane.bgtasks.deletion_task.hard_delete": "bulk",
    "plane.bgtasks.file_asset_task.delete_unbound_images": "bulk",
    "plane.bgtasks.file_asset_task.delete_unuploaded_file_asset": "bulk",
    "plane.bgtasks.exporter_expired_task.delete_old_s3_link": "bulk",
    "plane.bgtasks.cleanup_task.*": "bulk",
}
app.conf.task_queues = (Queue("celery", Exchange("celery"), routing_key="celery"), *SLOW_QUEUES)


def task_routes(external_queue: bool) -> dict:
    # Mail delivery and provider feedback use a dedicated queue so production can
    # attach a narrowly scoped AWS identity only to the mail worker.
    routes = {
        "plane.bgtasks.email_delivery_task.*": {"queue": "email"},
        "plane.ext.tasks.run_todoist_import": {"queue": "imports"},
    }
    if external_queue:
        routes.update({task: {"queue": queue} for task, queue in SLOW_TASKS.items()})
    return routes


app.conf.task_routes = task_routes(settings.EXTERNAL_QUEUE_ENABLED)

app.conf.beat_schedule = {
    # Intra day recurring jobs
    "check-every-five-minutes-to-send-email-notifications": {
        "task": "plane.bgtasks.email_notification_task.stack_email_notification",
        "schedule": crontab(minute="*/5"),  # Every 5 minutes
    },
    "check-every-five-minutes-to-unsnooze-intake-issues": {
        "task": "plane.bgtasks.issue_automation_task.unsnooze_expired_intake_issues",
        "schedule": crontab(minute="*/5"),  # Every 5 minutes
    },
    "recover-stale-secure-email-outbox": {
        "task": "plane.bgtasks.email_delivery_task.recover_stale_email_outbox",
        "schedule": crontab(minute="*/2"),
    },
    "dispatch-due-secure-email-outbox": {
        "task": "plane.bgtasks.email_delivery_task.dispatch_due_email_outbox",
        "schedule": crontab(minute="*"),
    },
    "expire-openpgp-keys": {
        "task": "plane.bgtasks.email_delivery_task.expire_openpgp_keys",
        "schedule": crontab(minute=15),
    },
    "consume-ses-email-events": {
        "task": "plane.bgtasks.email_delivery_task.consume_ses_email_events",
        "schedule": crontab(minute="*"),
    },
    "push-instance-metrics": {
        "task": "plane.license.bgtasks.telemetry_metrics.push_instance_metrics",
        "schedule": schedule(run_every=timedelta(minutes=METRICS_PUSH_INTERVAL_MINUTES)),
    },
    # Occurs once every day
    "check-every-day-to-delete-hard-delete": {
        "task": "plane.bgtasks.deletion_task.hard_delete",
        "schedule": crontab(hour=0, minute=0),  # UTC 00:00
    },
    "check-every-day-to-archive-and-close": {
        "task": "plane.bgtasks.issue_automation_task.archive_and_close_old_issues",
        "schedule": crontab(hour=1, minute=0),  # UTC 01:00
    },
    "check-every-day-to-delete_exporter_history": {
        "task": "plane.bgtasks.exporter_expired_task.delete_old_s3_link",
        "schedule": crontab(hour=1, minute=30),  # UTC 01:30
    },
    "check-every-hour-to-delete-file-asset": {
        "task": "plane.bgtasks.file_asset_task.delete_unuploaded_file_asset",
        "schedule": crontab(minute=20),  # Every hour
    },
    # Fork (FORK.md row 243): description images never bound to a record
    # and embedded nowhere, history and soft-deleted records included.
    "check-every-day-to-delete-unbound-images": {
        "task": "plane.bgtasks.file_asset_task.delete_unbound_images",
        "schedule": crontab(hour=4, minute=30),  # UTC 04:30
    },
    "check-every-day-to-delete-api-logs": {
        "task": "plane.bgtasks.cleanup_task.delete_api_logs",
        "schedule": crontab(hour=2, minute=30),  # UTC 02:30
    },
    "check-every-day-to-delete-email-notification-logs": {
        "task": "plane.bgtasks.cleanup_task.delete_email_notification_logs",
        "schedule": crontab(hour=2, minute=45),  # UTC 02:45
    },
    "check-every-day-to-delete-secure-email-records": {
        "task": "plane.bgtasks.email_delivery_task.cleanup_secure_email_records",
        "schedule": crontab(hour=2, minute=50),
    },
    "check-every-day-to-delete-page-versions": {
        "task": "plane.bgtasks.cleanup_task.delete_page_versions",
        "schedule": crontab(hour=3, minute=0),  # UTC 03:00
    },
    "check-every-day-to-delete-issue-description-versions": {
        "task": "plane.bgtasks.cleanup_task.delete_issue_description_versions",
        "schedule": crontab(hour=3, minute=15),  # UTC 03:15
    },
    "check-every-day-to-delete-webhook-logs": {
        "task": "plane.bgtasks.cleanup_task.delete_webhook_logs",
        "schedule": crontab(hour=3, minute=30),  # UTC 03:30
    },
    "check-every-day-to-delete-exporter-history": {
        "task": "plane.bgtasks.exporter_expired_task.delete_old_s3_link",
        "schedule": crontab(hour=3, minute=45),  # UTC 03:45
    },
    "reconcile-expired-import-sources": {
        "task": "plane.ext.tasks.cleanup_import_sources",
        "schedule": 300.0,
    },
    "reclaim-stalled-project-copies": {
        # Covers a worker killed mid-copy and a broker that never delivered the
        # dispatch. Resuming is safe: every phase skips what it already wrote.
        "task": "plane.ext.tasks.reclaim_stalled_project_copies",
        "schedule": crontab(minute="*/5"),
    },
    "dispatch-pending-todoist-imports": {
        "task": "plane.ext.tasks.dispatch_pending_imports",
        "schedule": 30.0,
    },
    # Recognized training invitations are materialized for reporting. Every
    # quarter hour is an incremental read of what Google says changed; the daily
    # full rescan is what may conclude that something disappeared, because an
    # incremental pass cannot see an event that moved out of the window.
    "dispatch-training-calendar-sweeps": {
        "task": "plane.ext.tasks.dispatch_training_calendar_sweeps",
        "schedule": crontab(minute="*/15"),
    },
    "prune-training-event-occurrences": {
        "task": "plane.ext.tasks.prune_training_event_occurrences",
        "schedule": crontab(hour=4, minute=10),
    },
    # Workshops scheduled in Hangar, written into the shared training calendar.
    # A minute is short enough that a coordinator sees the entry appear while
    # still looking at the screen, and the dispatcher costs one indexed query
    # when there is nothing to do.
    "dispatch-pending-calendar-syncs": {
        "task": "plane.ext.tasks.dispatch_pending_calendar_syncs",
        "schedule": 60.0,
    },
    # The authority on what the calendar should hold, as opposed to the helpers
    # in the scheduling views: deleting a work item cascades into its sessions
    # without passing through any of them.
    "reconcile-orphaned-calendar-events": {
        "task": "plane.ext.tasks.reconcile_orphaned_calendar_events",
        "schedule": crontab(minute="*/10"),
    },
    "recover-expired-todoist-import-leases": {
        "task": "plane.ext.tasks.recover_expired_import_leases",
        "schedule": 30.0,
    },
}


# Setup logging
def _json_handler():
    handler = logging.StreamHandler()
    handler.setFormatter(fmt=JsonFormatter('"%(levelname)s %(asctime)s %(module)s %(name)s %(message)s'))
    # Fork (see FORK.md): task arguments carry reset tokens, sign-in codes and
    # join tokens; the JSON formatter would print them with every task line.
    handler.addFilter(RedactTaskArgumentsFilter())
    # Database errors are logged by type and object names, not row values.
    handler.addFilter(RedactDatabaseErrorFilter())
    return handler


@after_setup_logger.connect
def setup_loggers(logger, *args, **kwargs):
    logger.addHandler(_json_handler())
    install_consumer_redaction()
    # Celery's own (colour) handler sits on this logger too and formats a
    # record before the JSON handler's filters run, so every handler and the
    # task trace logger get both filters. The pool's logger has its own handler.
    install_task_redaction(logger, logging.getLogger("multiprocessing"))
    install_database_error_redaction(logger, logging.getLogger(TRACE_LOGGER))


@after_setup_task_logger.connect
def setup_task_loggers(logger, *args, **kwargs):
    logger.addHandler(_json_handler())
    install_task_redaction(logger)
    install_database_error_redaction(logger)


# Fork (see FORK.md): the consumer logs a message it cannot run with its whole
# body; redact those lines for every handler, before the worker consumes.
install_consumer_redaction()
# A task failure line carries the exception and its traceback; database errors
# in it are reduced to their type and object names for every handler. The task
# filter comes first, because it needs the exception itself.
install_task_redaction(logging.getLogger(TRACE_LOGGER))
install_database_error_redaction(logging.getLogger(TRACE_LOGGER))

# Load task modules from all registered Django app configs.
app.autodiscover_tasks()

app.conf.beat_scheduler = "django_celery_beat.schedulers.DatabaseScheduler"
