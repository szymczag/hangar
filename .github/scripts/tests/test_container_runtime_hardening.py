# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from pathlib import Path
import unittest


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


class ContainerRuntimeHardeningTests(unittest.TestCase):
    def _read(self, relative_path):
        return (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8")

    def test_production_alpine_images_refresh_security_packages(self):
        paths = (
            "apps/admin/Dockerfile.admin",
            "apps/api/Dockerfile.api",
            "apps/live/Dockerfile.live",
            "apps/proxy/Dockerfile.ce",
            "apps/space/Dockerfile.space",
            "apps/web/Dockerfile.web",
            "deployments/aio/community/Dockerfile",
        )
        for path in paths:
            with self.subTest(path=path):
                dockerfile = self._read(path)
                self.assertIn("ARG APK_SECURITY_PATCH=2026-11-11", dockerfile)
                self.assertIn("apk upgrade --no-cache --available", dockerfile)

    def test_python_runtime_images_use_patched_base(self):
        self.assertIn("FROM docker.io/library/python:3.12.12-alpine", self._read("apps/api/Dockerfile.api"))
        self.assertIn(
            "FROM docker.io/library/python:3.12.12-alpine AS runner",
            self._read("deployments/aio/community/Dockerfile"),
        )

    def test_node_runtimes_do_not_depend_on_global_npm(self):
        for path in ("apps/live/Dockerfile.live", "apps/space/Dockerfile.space"):
            with self.subTest(path=path):
                self.assertIn("/usr/local/lib/node_modules/npm", self._read(path))
        self.assertIn(
            'CMD ["./node_modules/.bin/react-router-serve", "./build/server/index.js"]',
            self._read("apps/space/Dockerfile.space"),
        )
        self.assertIn(
            # Absolute: supervisord looks the command up before applying directory=.
            "command=/app/space/apps/space/node_modules/.bin/react-router-serve ./build/server/index.js",
            self._read("deployments/aio/community/supervisor.conf"),
        )

    def test_space_runtime_ships_production_dependencies_only(self):
        dockerfile = self._read("apps/space/Dockerfile.space")
        self.assertIn("FROM base AS runtime-deps", dockerfile)
        self.assertIn("pnpm install --offline --frozen-lockfile --prod --ignore-scripts", dockerfile)
        runner = dockerfile.split("FROM base AS runner", 1)[1]
        self.assertIn("--from=runtime-deps /app/node_modules ./node_modules", runner)
        self.assertIn("--from=runtime-deps /app/apps/space/node_modules ./apps/space/node_modules", runner)
        self.assertNotIn("--from=installer /app/node_modules", runner)
        self.assertNotIn("--from=installer /app/apps/space/node_modules", runner)

    def test_live_runtime_ships_production_dependencies_only(self):
        dockerfile = self._read("apps/live/Dockerfile.live")
        self.assertIn("FROM base AS runtime-deps", dockerfile)
        self.assertIn("pnpm install --offline --frozen-lockfile --prod --ignore-scripts", dockerfile)
        runner = dockerfile.split("FROM base AS runner", 1)[1]
        for path in ("/app/packages ./packages", "/app/apps/live/node_modules", "/app/node_modules ./node_modules"):
            with self.subTest(path=path):
                self.assertIn(f"--from=runtime-deps {path}", runner)
                self.assertNotIn(f"--from=installer {path}", runner)

    def test_custom_caddy_asserts_security_module_floors(self):
        dockerfile = self._read("apps/proxy/Dockerfile.ce")
        for module in (
            "golang.org/x/crypto@v0.60.0",
            "golang.org/x/net@v0.64.0",
            "golang.org/x/text@v0.44.0",
            "google.golang.org/grpc@v1.83.2",
            "github.com/go-jose/go-jose/v4@v4.1.6",
            "go.opentelemetry.io/otel@v1.46.0",
            "go.opentelemetry.io/otel/sdk@v1.46.0",
            "github.com/klauspost/compress@v1.20.2",
        ):
            with self.subTest(module=module):
                self.assertIn(module, dockerfile)
        self.assertEqual(dockerfile.count("go version -m /usr/bin/caddy"), 7)
        # The binary must be the Caddy release the builder names, not whatever
        # xcaddy or a module floor resolved.
        self.assertIn(
            "go version -m /usr/bin/caddy | grep -qE "
            '"github.com/caddyserver/caddy/v2[[:space:]]+${CADDY_VERSION}[[:space:]]"',
            dockerfile,
        )
        # The toolchain floor: Go 1.27.5 carries the stdlib advisory fixes
        # (CVE-2026-97054 in 1.27.4; CVE-2026-97044, CVE-2026-97047,
        # CVE-2026-97048, CVE-2026-97049, CVE-2026-97050 and CVE-2026-97053 in
        # 1.27.5), and the builder image must provide at least that.
        self.assertIn("go version /usr/bin/caddy | grep -qE ': go1\\.(27\\.([5-9]", dockerfile)
        self.assertIn("FROM docker.io/library/golang:1.27.5-alpine@sha256:", dockerfile)
        self.assertIn("go install github.com/caddyserver/xcaddy/cmd/xcaddy@${XCADDY_VERSION}", dockerfile)
        self.assertIn("CADDY_VERSION=v2.11.9", dockerfile)


if __name__ == "__main__":
    unittest.main()
