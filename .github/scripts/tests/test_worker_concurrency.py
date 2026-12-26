# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""How many processes docker-entrypoint-worker.sh asks Celery for (FORK.md row 316).

Without a number Celery starts one process per core of the host, for each
worker. The script runs here with stand-ins for python, nproc and celery.
"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPOSITORY_ROOT / "apps" / "api" / "bin" / "docker-entrypoint-worker.sh"


class WorkerConcurrencyTests(unittest.TestCase):
    def start(self, cores: int = 16, **environment: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as scratch:
            stubs = Path(scratch)
            (stubs / "python").write_text("#!/bin/sh\necho waited\n")
            (stubs / "nproc").write_text(f"#!/bin/sh\necho {cores}\n")
            (stubs / "celery").write_text('#!/bin/sh\necho "celery $*"\n')
            for stub in stubs.iterdir():
                stub.chmod(0o755)
            return subprocess.run(
                ["bash", str(SCRIPT)],
                cwd=REPOSITORY_ROOT / "apps" / "api",
                env={"PATH": f"{stubs}:/usr/bin:/bin", "SECRET_KEY": "unit-test-secret-key", **environment},
                capture_output=True,
                text=True,
                timeout=30,
            )

    def concurrency(self, **options) -> str:
        result = self.start(**options)
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = result.stdout.splitlines()[-1].split()
        values = [a.removeprefix("--concurrency=") for a in arguments if a.startswith("--concurrency")]
        self.assertEqual(len(values), 1, arguments)
        return values[0]

    def test_the_default_is_the_number_of_cores_up_to_a_ceiling(self):
        for queue, cores, expected in (
            ("default", 1, "1"),
            ("default", 2, "2"),
            ("default", 4, "4"),
            ("default", 16, "4"),
            ("email", 1, "1"),
            ("email", 2, "2"),
            ("email", 16, "2"),
            ("external", 1, "1"),
            ("external", 2, "1"),
            ("external", 3, "2"),
            ("external", 4, "2"),
            ("external", 16, "4"),
            ("imports", 1, "2"),
            ("imports", 16, "2"),
        ):
            with self.subTest(queue=queue, cores=cores):
                self.assertEqual(self.concurrency(cores=cores, HANGAR_WORKER_QUEUE=queue), expected)

    def test_a_set_value_is_used_as_given(self):
        for queue, name in (
            ("default", "CELERY_WORKER_CONCURRENCY"),
            ("email", "EMAIL_WORKER_CONCURRENCY"),
            ("external", "EXTERNAL_WORKER_CONCURRENCY"),
            ("imports", "TODOIST_IMPORT_WORKER_CONCURRENCY"),
        ):
            with self.subTest(queue=queue):
                self.assertEqual(self.concurrency(cores=2, HANGAR_WORKER_QUEUE=queue, **{name: "12"}), "12")

    def test_the_largest_value(self):
        self.assertEqual(self.concurrency(CELERY_WORKER_CONCURRENCY="64"), "64")

    def test_an_empty_value_means_the_default(self):
        self.assertEqual(self.concurrency(CELERY_WORKER_CONCURRENCY=""), "4")
        self.assertEqual(self.concurrency(HANGAR_WORKER_QUEUE="email", EMAIL_WORKER_CONCURRENCY=""), "2")

    def test_each_worker_reads_only_its_own_setting(self):
        """Celery's command line reads CELERY_WORKER_CONCURRENCY too, for every worker without the option."""
        others = {"CELERY_WORKER_CONCURRENCY": "9", "TODOIST_IMPORT_WORKER_CONCURRENCY": "7"}
        self.assertEqual(self.concurrency(HANGAR_WORKER_QUEUE="email", **others), "2")
        self.assertEqual(self.concurrency(HANGAR_WORKER_QUEUE="external", **others), "4")
        self.assertEqual(self.concurrency(EMAIL_WORKER_CONCURRENCY="9"), "4")

    def test_each_worker_reads_only_its_own_queue(self):
        for queue, expected in (
            ("default", "celery"),
            ("email", "email"),
            ("external", "external,bulk"),
            ("imports", "imports"),
        ):
            with self.subTest(queue=queue):
                arguments = self.start(HANGAR_WORKER_QUEUE=queue).stdout.splitlines()[-1].split()
                self.assertEqual(arguments[arguments.index("-Q") + 1], expected)

    def test_anything_but_a_whole_number_up_to_64_stops_the_start(self):
        for queue, name in (
            ("default", "CELERY_WORKER_CONCURRENCY"),
            ("email", "EMAIL_WORKER_CONCURRENCY"),
            ("external", "EXTERNAL_WORKER_CONCURRENCY"),
        ):
            for value in ("0", "-1", "2.5", "four", "4 ", "4,2", "65", "1000000", "9" * 30):
                with self.subTest(name=name, value=value):
                    result = self.start(HANGAR_WORKER_QUEUE=queue, **{name: value})
                    self.assertEqual(result.returncode, 64)
                    self.assertIn(f"{name} must be a whole number from 1 to 64, got: {value}", result.stderr)
                    self.assertEqual(result.stdout, "", "it must stop before it waits for the database")


if __name__ == "__main__":
    unittest.main()
