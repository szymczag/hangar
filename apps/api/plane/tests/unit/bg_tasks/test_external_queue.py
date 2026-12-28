# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Slow tasks have queues and a worker of their own (FORK.md row 321)."""

import logging
from pathlib import Path
from unittest import mock

import pytest
from amqp.exceptions import AccessRefused, NotFound
from amqp.protocol import queue_declare_ok_t
from celery.app.routes import MapRoute
from django.conf import settings

from plane.celery import SLOW_QUEUES, SLOW_TASKS, app, task_routes
from plane.ext.models import ProjectCopyJob
from plane.ext.tasks import reclaim_stalled_project_copies
from plane.utils.external_queue import check_external_queue

MOVED = {
    "external": {
        "plane.bgtasks.webhook_task.webhook_send_task",
        "plane.bgtasks.work_item_link_task.crawl_work_item_link_title",
        "plane.bgtasks.file_asset_task.download_oauth_avatar",
        "plane.ext.tasks.sweep_training_calendar",
        "plane.ext.tasks.sync_workshop_calendar_events",
    },
    "bulk": {
        "plane.bgtasks.export_task.issue_export_task",
        "plane.bgtasks.analytic_plot_export.analytic_export_task",
        "plane.ext.tasks.copy_project_work_items",
        "plane.bgtasks.deletion_task.hard_delete",
        "plane.bgtasks.file_asset_task.delete_unbound_images",
        "plane.bgtasks.file_asset_task.delete_unuploaded_file_asset",
        "plane.bgtasks.exporter_expired_task.delete_old_s3_link",
        "plane.bgtasks.cleanup_task.delete_api_logs",
        "plane.bgtasks.cleanup_task.delete_email_notification_logs",
        "plane.bgtasks.cleanup_task.delete_page_versions",
        "plane.bgtasks.cleanup_task.delete_issue_description_versions",
        "plane.bgtasks.cleanup_task.delete_webhook_logs",
    },
}


def tasks_routed_to(queue, routes):
    app.loader.import_default_modules()
    route = MapRoute(routes)
    return {name for name in app.tasks if (route(name) or {}).get("queue") == queue}


@pytest.mark.unit
class TestRoutes:
    @pytest.mark.parametrize("queue", ["external", "bulk"])
    def test_the_setting_moves_exactly_the_slow_tasks(self, queue):
        assert tasks_routed_to(queue, task_routes(True)) == MOVED[queue]

    def test_without_the_setting_nothing_moves(self):
        assert task_routes(False) == {
            "plane.bgtasks.email_delivery_task.*": {"queue": "email"},
            "plane.ext.tasks.run_todoist_import": {"queue": "imports"},
        }
        assert app.conf.task_routes == task_routes(False)

    @pytest.mark.parametrize("queue", ["email", "imports"])
    def test_the_other_queues_keep_their_tasks(self, queue):
        assert tasks_routed_to(queue, task_routes(True)) == tasks_routed_to(queue, task_routes(False)) != set()

    def test_every_entry_names_a_task_that_exists(self):
        for entry, queue in SLOW_TASKS.items():
            assert tasks_routed_to(queue, {entry: {"queue": queue}}), entry


@pytest.mark.unit
class TestQueue:
    def test_the_worker_reads_every_slow_queue(self):
        script = (Path(settings.BASE_DIR).parent / "bin" / "docker-entrypoint-worker.sh").read_text()
        names = [queue.name for queue in SLOW_QUEUES]
        assert set(names) == set(SLOW_TASKS.values())
        assert f"-Q {','.join(names)} -n external@%h" in script

    @pytest.mark.parametrize("queue", SLOW_QUEUES, ids=lambda queue: queue.name)
    def test_the_broker_hands_unread_messages_to_the_default_queue(self, queue):
        """These arguments are permanent: RabbitMQ refuses a queue declared again with others."""
        channel = mock.Mock()
        queue(channel).queue_declare()
        declared = channel.prepare_queue_arguments.call_args
        assert declared.args[0] == {"x-dead-letter-exchange": "", "x-dead-letter-routing-key": "celery"}
        assert declared.kwargs["message_ttl"] == 6 * 60 * 60
        assert queue.durable

    def test_the_default_queue_is_declared_as_before(self):
        queue = app.amqp.queues[app.conf.task_default_queue]
        assert (queue.name, queue.exchange.name, queue.exchange.type, queue.routing_key) == (
            "celery",
            "celery",
            "direct",
            "celery",
        )
        assert not queue.queue_arguments and queue.message_ttl is None


@pytest.mark.unit
class TestCheck:
    def run(self, caplog, **declare):
        connection = mock.MagicMock()
        connection.__enter__.return_value.default_channel.queue_declare.configure_mock(**declare)
        with (
            mock.patch.object(type(app), "connection_for_read", return_value=connection),
            mock.patch.object(logging.getLogger("plane.worker"), "propagate", True),
            caplog.at_level(logging.ERROR, logger="plane.worker"),
        ):
            check_external_queue()
        return caplog.text

    def test_waiting_messages_without_a_worker_are_reported(self, caplog):
        text = self.run(caplog, return_value=queue_declare_ok_t("external", 7, 0))
        for queue in ("external", "bulk"):
            assert f"7 webhooks, exports or other slow tasks wait and no worker reads the queue '{queue}'" in text
        assert "HANGAR_WORKER_QUEUE=external" in text

    @pytest.mark.parametrize("messages, consumers", [(7, 1), (0, 0), (0, 1)])
    def test_anything_else_is_silent(self, caplog, messages, consumers):
        assert self.run(caplog, return_value=queue_declare_ok_t("external", messages, consumers)) == ""

    def test_a_queue_nobody_declared_yet_is_silent(self, caplog):
        assert self.run(caplog, side_effect=NotFound()) == ""

    @pytest.fixture
    def broker(self, caplog, settings):
        """A broker that answers a passive declare by queue name; a refusal closes the channel."""
        settings.EXTERNAL_QUEUE_ENABLED = True
        answers = {}

        def connect(*_):
            channel = mock.Mock(is_open=True)

            def declare(queue, passive):
                assert passive and channel.is_open
                if isinstance(answers[queue], Exception):
                    channel.is_open = False
                    raise answers[queue]
                return answers[queue]

            channel.queue_declare.side_effect = declare
            connection = mock.MagicMock(default_channel=channel)
            connection.__enter__.return_value = connection
            return connection

        with (
            mock.patch.object(type(app), "connection_for_read", side_effect=connect),
            mock.patch.object(logging.getLogger("plane.worker"), "propagate", True),
            caplog.at_level(logging.INFO, logger="plane.worker"),
        ):
            yield answers

    REFUSED = AccessRefused(
        "ACCESS_REFUSED - configure access to queue 'external' in vhost 'secret-vhost' refused for user 'secret-user'",
        (50, 10),
    )

    def test_a_refused_queue_is_named_and_the_other_is_still_checked(self, broker, caplog):
        broker.update(external=self.REFUSED, bulk=queue_declare_ok_t("bulk", 7, 0))
        check_external_queue()
        refused, waiting = caplog.records
        assert "no rights to the queue 'external'" in refused.getMessage()
        assert "configure, write and read" in refused.getMessage()
        assert refused.levelno == logging.ERROR and not refused.exc_info
        assert "secret" not in caplog.text
        assert "no worker reads the queue 'bulk'" in waiting.getMessage()

    def test_each_refused_queue_has_one_line(self, broker, caplog):
        broker.update(external=self.REFUSED, bulk=self.REFUSED)
        check_external_queue()
        external, bulk = caplog.messages
        assert "'external'" in external and "'bulk'" in bulk

    def test_the_calling_task_finishes_when_the_queues_are_refused(self, broker):
        broker.update(external=self.REFUSED, bulk=self.REFUSED)
        with (
            mock.patch.object(ProjectCopyJob, "objects") as jobs,
            mock.patch("plane.ext.tasks.copy_project_work_items") as copy,
        ):
            jobs.filter.return_value.values_list.return_value.__getitem__.return_value = ["job"]
            assert reclaim_stalled_project_copies() == 1
        copy.apply_async.assert_called_once_with(args=["job"])

    def test_a_refused_queue_that_nothing_uses_is_silent(self, broker, caplog, settings):
        settings.EXTERNAL_QUEUE_ENABLED = False
        broker.update(external=self.REFUSED, bulk=self.REFUSED)
        check_external_queue()
        assert caplog.messages == []

    def test_a_refused_login_is_not_reported_as_missing_queue_rights(self, caplog):
        """It has the same code and type, but comes from the connection."""
        login = AccessRefused("ACCESS_REFUSED - Login was refused")
        connection = mock.MagicMock()
        type(connection.__enter__.return_value).default_channel = mock.PropertyMock(side_effect=login)
        with (
            mock.patch.object(type(app), "connection_for_read", return_value=connection),
            pytest.raises(AccessRefused),
        ):
            check_external_queue()

    def test_a_task_that_older_releases_know_runs_it(self):
        """Beat keeps its entries in the database, so an entry for a new task would outlive a rollback."""
        with (
            mock.patch.object(ProjectCopyJob, "objects") as jobs,
            mock.patch("plane.ext.tasks.check_external_queue") as check,
        ):
            jobs.filter.return_value.values_list.return_value = []
            assert reclaim_stalled_project_copies() == 0
        check.assert_called_once_with()
        assert "plane.ext.tasks.reclaim_stalled_project_copies" in {
            entry["task"] for entry in app.conf.beat_schedule.values()
        }
        assert not [name for name in app.tasks if "check_external_queue" in name]
