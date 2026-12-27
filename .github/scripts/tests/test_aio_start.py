# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The all-in-one image's entrypoint must start with the volumes it documents.

A host directory mounted at /app/logs hides the log directories baked into the
image, and supervisord refuses to start when a log file's directory is missing,
so start.sh recreates them on every boot (upstream makeplane/plane#9818).

The secrets the container generates on first boot are kept on the data volume
(/app/data), not in the container layer: a container recreated from a new image
kept the image's template plane.env and generated a new SECRET_KEY, signing
everybody out and making saved instance settings unreadable (upstream
makeplane/plane#9987, adapted). The tests run start.sh's own functions against a
temporary plane.env and data directory.
"""

import configparser
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
AIO = REPOSITORY_ROOT / "deployments" / "aio" / "community"
START = AIO / "start.sh"
SUPERVISOR = AIO / "supervisor.conf"


def _shell_function(source: str, name: str) -> str:
    match = re.search(rf"^{name}\(\)\s*\{{.*?^}}$", source, re.DOTALL | re.MULTILINE)
    if match is None:
        raise AssertionError(f"start.sh has no {name}()")
    return match.group(0)


class LogDirectoryTests(unittest.TestCase):
    def test_every_supervisor_log_directory_is_created_before_supervisord(self):
        directories = {
            str(Path(path).parent)
            for path in re.findall(r"^std(?:out|err)_logfile=(\S+)$", SUPERVISOR.read_text(), re.MULTILINE)
        }
        self.assertTrue(directories)
        main = _shell_function(START.read_text(), "main")
        before_supervisord = main.split("/usr/local/bin/supervisord", 1)[0]
        created = set()
        for line in re.findall(r"^\s*mkdir -p (.+)$", before_supervisord, re.MULTILINE):
            created.update(line.split())
        self.assertEqual(directories - created, set())


class SupervisorCommandTests(unittest.TestCase):
    """supervisord looks a program's command up before it changes to directory=.

    space's relative `./node_modules/.bin/react-router-serve` was therefore never
    found (spawnerr, FATAL), and /spaces/ answered 502 in the all-in-one image.
    """

    def programs(self) -> dict:
        programs = {}
        for name, body in re.findall(r"^\[program:([^\]]+)\]\n(.*?)(?=^\[|\Z)", SUPERVISOR.read_text(), re.DOTALL | re.MULTILINE):
            command = re.search(r"^command=(.+)$", body, re.MULTILINE)
            self.assertIsNotNone(command, name)
            programs[name] = command.group(1).split()[0]
        return programs

    def test_every_command_is_absolute_or_found_on_path(self):
        programs = self.programs()
        self.assertIn("space", programs)
        for name, executable in programs.items():
            with self.subTest(program=name):
                self.assertTrue(
                    executable.startswith("/") or "/" not in executable,
                    f"{name}: {executable} is relative to directory=, which supervisord applies after the lookup",
                )

    def test_space_runs_the_binary_its_image_runs(self):
        self.assertEqual(
            self.programs()["space"], "/app/space/apps/space/node_modules/.bin/react-router-serve"
        )
        dockerfile = (REPOSITORY_ROOT / "apps" / "space" / "Dockerfile.space").read_text()
        self.assertIn("WORKDIR /app/apps/space", dockerfile)
        self.assertIn('CMD ["./node_modules/.bin/react-router-serve", "./build/server/index.js"]', dockerfile)
        self.assertIn("COPY --from=space-img /app /app/space", (AIO / "Dockerfile").read_text())


class ShutdownTests(unittest.TestCase):
    """`docker stop` must reach supervisord, and supervisord must stop its programs cleanly.

    start.sh used to start supervisord as a child of bash. Bash as PID 1 ignores
    SIGTERM, so the runtime waited out its timeout and then SIGKILLed every
    program, live included, with documents still open in memory.
    """

    def setUp(self):
        self.config = configparser.RawConfigParser(inline_comment_prefixes=(";",))
        self.config.read_string(SUPERVISOR.read_text())
        self.programs = {
            section.split(":", 1)[1]: self.config[section]
            for section in self.config.sections()
            if section.startswith("program:")
        }
        self.assertIn("live", self.programs)

    def test_start_sh_replaces_itself_with_supervisord(self):
        main = _shell_function(START.read_text(), "main")
        statements = [
            line.strip() for line in main.splitlines()[1:-1] if line.strip() and not line.strip().startswith("#")
        ]
        self.assertEqual(
            statements[-1], "exec /usr/local/bin/supervisord -c /etc/supervisor/conf.d/supervisor.conf"
        )
        self.assertEqual(START.read_text().count("/usr/local/bin/supervisord"), 1)

    def test_supervisord_stays_in_the_foreground(self):
        self.assertEqual(self.config["supervisord"]["nodaemon"], "true")

    def test_every_program_is_stopped_with_sigterm_and_a_deadline(self):
        for name, program in self.programs.items():
            with self.subTest(program=name):
                self.assertEqual(program.get("stopsignal"), "TERM")
                self.assertGreaterEqual(int(program.get("stopwaitsecs", "0")), 10)

    def test_live_gets_as_long_to_store_documents_as_under_compose(self):
        compose = (REPOSITORY_ROOT / "deployments" / "cli" / "community" / "docker-compose.yml").read_text()
        live = compose[compose.index("\n  live:\n") :]
        grace = re.search(r"^    stop_grace_period: (\d+)s$", live, re.MULTILINE)
        self.assertIsNotNone(grace, "Compose no longer sets live's stop_grace_period")
        self.assertGreaterEqual(int(self.programs["live"]["stopwaitsecs"]), int(grace.group(1)))

    def test_live_stops_while_the_api_still_serves(self):
        # supervisord stops the highest priority first; live stores documents through the API.
        self.assertGreater(int(self.programs["live"]["priority"]), int(self.programs["api"]["priority"]))

    def test_programs_are_their_own_process_not_a_shell_wrapper(self):
        # `sh -c "<one command>"` execs that command, and every entrypoint script
        # ends in exec, so SIGTERM reaches the server itself. A compound command
        # would leave sh in between, and sh does not forward the signal.
        for name, program in self.programs.items():
            command = program["command"]
            if command.startswith("sh -c "):
                with self.subTest(program=name):
                    self.assertNotRegex(command, r"[;&|]")


class SlowTaskTests(unittest.TestCase):
    """FORK.md row 321: the setting without the worker delays every webhook by hours."""

    def test_the_setting_and_the_worker_come_together(self):
        config = configparser.ConfigParser(interpolation=None)
        config.read(SUPERVISOR)
        self.assertEqual(config["supervisord"]["environment"], 'EXTERNAL_QUEUE_ENABLED="1"')
        self.assertEqual(config["program:external-worker"]["environment"], 'HANGAR_WORKER_QUEUE="external"')
        self.assertEqual(config["program:external-worker"]["command"], config["program:worker"]["command"])
        self.assertNotIn("environment", config["program:worker"])


class ControlSocketTests(unittest.TestCase):
    """`supervisorctl status`, which the README documents, needs a control socket.

    It is a unix socket in a root-only directory; supervisord must never listen
    on TCP, where every container on the same network could stop the services.
    """

    def setUp(self):
        self.config = configparser.RawConfigParser(inline_comment_prefixes=(";",))
        self.config.read_string(SUPERVISOR.read_text())

    def test_the_socket_is_unix_and_root_only(self):
        self.assertNotIn("inet_http_server", self.config.sections())
        server = self.config["unix_http_server"]
        socket = Path(server["file"])
        self.assertEqual(socket.parent, Path("/run/supervisor"))
        self.assertEqual(server["chmod"], "0700")
        self.assertEqual(server["chown"], "root:root")
        self.assertEqual(self.config["supervisorctl"]["serverurl"], f"unix://{socket}")
        self.assertIn("rpcinterface:supervisor", self.config.sections())

    def test_start_sh_creates_the_socket_directory_root_only_before_supervisord(self):
        main = _shell_function(START.read_text(), "main")
        before = main.split("exec /usr/local/bin/supervisord", 1)[0]
        self.assertIn("mkdir -p /run/supervisor", before)
        self.assertIn("chmod 0700 /run/supervisor", before)

    def test_supervisorctl_finds_the_configuration(self):
        dockerfile = (AIO / "Dockerfile").read_text()
        self.assertIn("RUN ln -s /etc/supervisor/conf.d/supervisor.conf /etc/supervisord.conf", dockerfile)


class ProxyRouteTests(unittest.TestCase):
    """/spaces without its slash matched no space route and served the web app."""

    def test_spaces_redirects_to_its_slash_like_compose(self):
        line = "redir /spaces /spaces/ permanent"
        aio = (REPOSITORY_ROOT / "apps" / "proxy" / "Caddyfile.aio.ce").read_text()
        compose = (REPOSITORY_ROOT / "apps" / "proxy" / "Caddyfile.ce").read_text()
        self.assertIn(line, compose)
        self.assertIn(line, aio)
        self.assertLess(aio.index(line), aio.index("handle_path /* {"))


TEMPLATE = (AIO / "variables.env").read_text()

REQUIRED = {
    "DOMAIN_NAME": "hangar.example.com",
    "DATABASE_URL": "postgresql://hangar:hangar@db/hangar",
    "REDIS_URL": "redis://cache:6379",
    "AMQP_URL": "amqp://hangar:hangar@mq:5672/hangar",
    "AWS_REGION": "us-east-1",
    "AWS_ACCESS_KEY_ID": "access",
    "AWS_SECRET_ACCESS_KEY": "secret",
    "AWS_S3_BUCKET_NAME": "uploads",
}


def _env(path: Path) -> dict:
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values.setdefault(key, value)
    return values


class SecretPersistenceTests(unittest.TestCase):
    """Each "container" is a fresh copy of the image's plane.env; the data directory persists."""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data, True)
        self.secrets = self.data / "secrets.env"
        # start.sh without its final call to main.
        self.functions = re.sub(r'^main "\$@"\s*$', "", START.read_text(), flags=re.MULTILINE)
        self.assertNotIn('main "$@"', self.functions)

    def new_container(self, plane_env: str = TEMPLATE) -> Path:
        layer = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, layer, True)
        (layer / "plane.env").write_text(plane_env)
        return layer

    def boot(self, layer: Path, **environment) -> subprocess.CompletedProcess:
        env = {
            "PATH": os.environ["PATH"],
            "HANGAR_SECRETS_FILE": str(self.secrets),
            **REQUIRED,
            **environment,
        }
        return subprocess.run(
            ["bash", "-e", "-c", self.functions + "\nupdate_env_file\n"],
            cwd=layer,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def boot_ok(self, layer: Path, **environment) -> dict:
        result = self.boot(layer, **environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return _env(layer / "plane.env")

    def test_first_boot_generates_secrets_on_the_data_volume(self):
        env = self.boot_ok(self.new_container())
        stored = _env(self.secrets)
        for name in ("SECRET_KEY", "LIVE_SERVER_SECRET_KEY"):
            with self.subTest(name=name):
                self.assertRegex(stored[name], r"^[A-Za-z0-9]{50}$")
                self.assertEqual(env[name], stored[name])
        self.assertNotEqual(stored["SECRET_KEY"], stored["LIVE_SERVER_SECRET_KEY"])
        self.assertEqual(stat.S_IMODE(self.secrets.stat().st_mode), 0o600)

    def test_a_restart_keeps_the_secrets(self):
        layer = self.new_container()
        first = self.boot_ok(layer)
        second = self.boot_ok(layer)
        for name in ("SECRET_KEY", "LIVE_SERVER_SECRET_KEY"):
            self.assertEqual(second[name], first[name])

    def test_a_recreated_container_keeps_the_secrets(self):
        first = self.boot_ok(self.new_container())
        recreated = self.boot_ok(self.new_container())
        for name in ("SECRET_KEY", "LIVE_SERVER_SECRET_KEY"):
            with self.subTest(name=name):
                self.assertEqual(recreated[name], first[name])

    def test_secrets_a_container_kept_in_its_layer_move_to_the_data_volume(self):
        """A container started by an older image holds its generated keys in plane.env."""
        old_layer = re.sub(r"^SECRET_KEY=.*$", "SECRET_KEY=keptFromTheOldLayer", TEMPLATE, flags=re.MULTILINE)
        old_layer = re.sub(
            r"^LIVE_SERVER_SECRET_KEY=.*$",
            "LIVE_SERVER_SECRET_KEY=liveKeptFromTheOldLayer",
            old_layer,
            flags=re.MULTILINE,
        )
        self.assertNotEqual(old_layer, TEMPLATE)
        env = self.boot_ok(self.new_container(old_layer))
        self.assertEqual(env["SECRET_KEY"], "keptFromTheOldLayer")
        self.assertEqual(_env(self.secrets)["SECRET_KEY"], "keptFromTheOldLayer")
        self.assertEqual(_env(self.secrets)["LIVE_SERVER_SECRET_KEY"], "liveKeptFromTheOldLayer")

        recreated = self.boot_ok(self.new_container())
        self.assertEqual(recreated["SECRET_KEY"], "keptFromTheOldLayer")
        self.assertEqual(recreated["LIVE_SERVER_SECRET_KEY"], "liveKeptFromTheOldLayer")

    def test_an_explicit_secret_wins_and_is_not_written_to_the_volume(self):
        env = self.boot_ok(self.new_container(), SECRET_KEY="operator&chosen|value\\x")
        self.assertEqual(env["SECRET_KEY"], "operator&chosen|value\\x")
        self.assertNotIn("SECRET_KEY", _env(self.secrets))

    def test_a_template_value_in_the_environment_counts_as_unset(self):
        for name, template in (
            ("SECRET_KEY", "60gp0byfz2dvffa45cxl20p1scy9xbpf6d8c5y0geejgkyp1b5"),
            ("LIVE_SERVER_SECRET_KEY", "secret-key"),
        ):
            with self.subTest(name=name):
                env = self.boot_ok(self.new_container(), **{name: template})
                self.assertNotEqual(env[name], template)
                self.assertEqual(env[name], _env(self.secrets)[name])

    def test_start_fails_when_the_secrets_cannot_be_kept(self):
        blocker = self.data / "not-a-directory"
        blocker.write_text("")
        self.secrets = blocker / "secrets.env"
        result = self.boot(self.new_container())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Could not write", result.stderr)


class DomainNameTests(unittest.TestCase):
    """DOMAIN_NAME may carry a port, so WEB_URL and redirects keep it."""

    def boot(self, domain: str) -> subprocess.CompletedProcess:
        functions = re.sub(r'^main "\$@"\s*$', "", START.read_text(), flags=re.MULTILINE)
        layer = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, layer, True)
        (layer / "plane.env").write_text(TEMPLATE)
        result = subprocess.run(
            ["bash", "-e", "-c", functions + "\nupdate_env_file\n"],
            cwd=layer,
            env={
                "PATH": os.environ["PATH"],
                "HANGAR_SECRETS_FILE": str(layer / "secrets.env"),
                **REQUIRED,
                "DOMAIN_NAME": domain,
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        result.env = _env(layer / "plane.env")
        return result

    def test_a_host_with_a_port_is_kept_in_the_urls(self):
        for domain in ("hangar.example.com:8443", "192.168.1.10:18490", "localhost:8080"):
            with self.subTest(domain=domain):
                result = self.boot(domain)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.env["WEB_URL"], f"http://{domain}")
                self.assertEqual(result.env["CORS_ALLOWED_ORIGINS"], f"http://{domain},https://{domain}")

    def test_invalid_domains_and_ports_are_refused(self):
        for domain in ("hangar.example.com:0", "hangar.example.com:65536", "hangar.example.com:", "bad_host:80", ":80", "a:b:80"):
            with self.subTest(domain=domain):
                result = self.boot(domain)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("not a valid FQDN or IP address", result.stdout)


class LiveAddressTests(unittest.TestCase):
    """The API converts copied descriptions through Live and skips it silently without LIVE_BASE_URL."""

    def boot(self, **environment) -> dict:
        functions = re.sub(r'^main "\$@"\s*$', "", START.read_text(), flags=re.MULTILINE)
        layer = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, layer, True)
        (layer / "plane.env").write_text(TEMPLATE)
        result = subprocess.run(
            ["bash", "-e", "-c", functions + "\nupdate_env_file\n"],
            cwd=layer,
            env={
                "PATH": os.environ["PATH"],
                "HANGAR_SECRETS_FILE": str(layer / "secrets.env"),
                **REQUIRED,
                **environment,
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return _env(layer / "plane.env")

    def test_the_api_is_pointed_at_the_live_server_in_the_container(self):
        self.assertEqual(self.boot()["LIVE_BASE_URL"], "http://localhost:3005")
        self.assertEqual(_env(AIO / "variables.env")["LIVE_BASE_URL"], "http://localhost:3005")
        supervisor = (AIO / "supervisor.conf").read_text()
        live = supervisor[supervisor.index("[program:live]") :].split("\n[", 1)[0]
        self.assertIn("PORT=3005", live)

    def test_an_explicit_live_address_wins(self):
        env = self.boot(LIVE_BASE_URL="http://live.internal:3000")
        self.assertEqual(env["LIVE_BASE_URL"], "http://live.internal:3000")


class EnvFileQuotingTests(unittest.TestCase):
    """Values reach plane.env and the services verbatim (sed and xargs altered them)."""

    def run_functions(self, plane_env: str, body: str) -> subprocess.CompletedProcess:
        functions = re.sub(r'^main "\$@"\s*$', "", START.read_text(), flags=re.MULTILINE)
        layer = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, layer, True)
        (layer / "plane.env").write_text(plane_env)
        result = subprocess.run(
            ["bash", "-e", "-c", functions + "\n" + body],
            cwd=layer,
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        result.layer = layer
        return result

    def test_the_anonymous_rates_can_be_set_with_e(self):
        """plane.env wins over the container's environment, so it must not list them."""
        names = _env(AIO / "variables.env")
        self.assertNotIn("ANON_RATE_LIMIT", names)
        self.assertNotIn("INSTANCE_RATE_LIMIT", names)
        result = self.run_functions(
            (AIO / "variables.env").read_text(),
            'INSTANCE_RATE_LIMIT=600/minute\nexport INSTANCE_RATE_LIMIT\nexport_env_file\nenv',
        )
        self.assertIn("INSTANCE_RATE_LIMIT=600/minute", result.stdout.splitlines())

    def test_the_worker_processes_can_be_set_with_e(self):
        """The same for CELERY_WORKER_CONCURRENCY; its mail counterpart has no worker here."""
        self.assertNotIn("CELERY_WORKER_CONCURRENCY", _env(AIO / "variables.env"))
        result = self.run_functions(
            (AIO / "variables.env").read_text(),
            "CELERY_WORKER_CONCURRENCY=6\nexport CELERY_WORKER_CONCURRENCY\nexport_env_file\nenv",
        )
        self.assertIn("CELERY_WORKER_CONCURRENCY=6", result.stdout.splitlines())

    def test_update_env_value_writes_special_characters_verbatim(self):
        value = r"a&b|c\d e/f"
        result = self.run_functions(
            "AWS_SECRET_ACCESS_KEY=old\nOTHER=1\n",
            f"update_env_value AWS_SECRET_ACCESS_KEY '{value}'\n",
        )
        self.assertEqual(
            (result.layer / "plane.env").read_text(), f"AWS_SECRET_ACCESS_KEY={value}\nOTHER=1\n"
        )

    def test_update_env_value_keeps_a_value_when_given_none(self):
        result = self.run_functions("KEPT=1\n", "update_env_value KEPT ''\nupdate_env_value ADDED ''\n")
        self.assertEqual((result.layer / "plane.env").read_text(), "KEPT=1\nADDED=\n")

    def test_plane_env_is_exported_without_word_splitting(self):
        result = self.run_functions(
            "# comment=ignored\n"
            'CERT_ACME_DNS="acme_dns cloudflare token"\n'
            "SPACED=two words\n"
            "URL=postgresql://u:p@h/d?a=b\n"
            "SINGLE='quoted'\n",
            "export_env_file\n"
            'printf "%s\\n" "$CERT_ACME_DNS" "$SPACED" "$URL" "$SINGLE"\n',
        )
        self.assertEqual(
            result.stdout.splitlines(),
            ["acme_dns cloudflare token", "two words", "postgresql://u:p@h/d?a=b", "quoted"],
        )


if __name__ == "__main__":
    unittest.main()
