# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from pathlib import Path
import re
import unittest


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_PATH = REPOSITORY_ROOT / ".github" / "workflows" / "build-branch.yml"
API_DOCKERFILE_PATH = REPOSITORY_ROOT / "apps" / "api" / "Dockerfile.api"
LIVE_DOCKERFILE_PATH = REPOSITORY_ROOT / "apps" / "live" / "Dockerfile.live"


class ReleaseWorkflowContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW_PATH.read_text(encoding="utf-8")

    def test_only_namespaced_release_tags_trigger_publication(self):
        self.assertIn('      - "hangar-v[0-9]+.[0-9]+.[0-9]+"', self.workflow)
        self.assertIn('      - "hangar-v[0-9]+.[0-9]+.[0-9]+-*"', self.workflow)
        self.assertNotIn('      - "v[0-9]+.[0-9]+.[0-9]+"', self.workflow)
        self.assertNotIn('      - "v[0-9]+.[0-9]+.[0-9]+-*"', self.workflow)

    def test_workflow_consumes_validated_metadata(self):
        self.assertIn("python3 .github/scripts/release_metadata.py", self.workflow)
        self.assertIn("--format github-output", self.workflow)
        self.assertIn("Require release commit on preview", self.workflow)
        self.assertIn("Require a verified annotated release tag", self.workflow)
        self.assertIn("Signed tag name does not match the pushed release ref", self.workflow)

    def test_immutable_tag_checks_fail_closed(self):
        self.assertIn("Log in to GHCR for immutable-tag checks", self.workflow)
        self.assertIn("Could not prove that immutable image tag is unused", self.workflow)
        self.assertIn("GitHub Release immutability check failed", self.workflow)

    def test_cosign_is_verified_before_release_publication(self):
        self.assertEqual(self.workflow.count("sigstore/cosign-installer@"), 1)
        self.assertIn("name: Prepare release signing tool", self.workflow)
        self.assertIn("needs: [setup, signing_tools]", self.workflow)
        self.assertIn("name: cosign-${{ github.run_id }}", self.workflow)
        self.assertEqual(self.workflow.count("actions/download-artifact@"), 4)
        self.assertIn("needs: [setup, signing_tools, components]", self.workflow)

        preflight_position = self.workflow.index("name: Prepare release signing tool")
        approval_position = self.workflow.index("name: Approve release publication")
        first_build_position = self.workflow.index("name: Build image")
        self.assertLess(preflight_position, approval_position)
        self.assertLess(preflight_position, first_build_position)

        components = self.workflow.split("  components:", maxsplit=1)[1].split(
            "  aio:", maxsplit=1
        )[0]
        aio = self.workflow.split("  aio:", maxsplit=1)[1].split(
            "  preview_helm_e2e:", maxsplit=1
        )[0]
        chart = self.workflow.split("  chart:", maxsplit=1)[1].split(
            "  verify_publication:", maxsplit=1
        )[0]
        for publication_job in (components, aio, chart):
            restore_position = publication_job.index("name: Restore verified Cosign")
            publish_position = publication_job.index(
                "name: Build image"
                if "name: Build image" in publication_job
                else "name: Publish and verify chart"
            )
            self.assertLess(restore_position, publish_position)

    def test_cosign_signing_retries_transient_service_failures(self):
        # Four signing steps, and the push of the chart.
        self.assertEqual(self.workflow.count("for attempt in 1 2 3; do"), 5)
        self.assertEqual(
            self.workflow.count('echo "Cosign signing failed after $attempt attempts"'),
            4,
        )
        self.assertEqual(
            self.workflow.count('echo "Chart push failed after $attempt attempts"'), 1
        )
        self.assertEqual(self.workflow.count("sleep $((attempt * 15))"), 5)

    def test_github_release_uses_the_git_tag_not_the_product_version(self):
        self.assertIn('gh release create "$GIT_TAG"', self.workflow)
        self.assertIn("--verify-tag", self.workflow)
        self.assertNotIn('gh release create "$VERSION"', self.workflow)
        self.assertNotIn("--generate-notes", self.workflow)

    def test_release_notes_use_curated_input_and_published_evidence(self):
        self.assertIn("Validate curated release notes", self.workflow)
        self.assertIn("release_notes.py validate", self.workflow)
        self.assertIn("release_notes.py generate", self.workflow)
        self.assertIn('--commit-sha "$GITHUB_SHA"', self.workflow)
        self.assertIn("--release-pages release-pages.json", self.workflow)
        self.assertGreaterEqual(
            self.workflow.count("--transition-reviews docs/releases/upstream-transition-reviews.json"),
            2,
        )
        self.assertIn("gh api --paginate --slurp", self.workflow)
        self.assertIn("docker buildx imagetools inspect", self.workflow)

    def test_release_requires_synchronized_kubernetes_documentation(self):
        self.assertIn("Validate Kubernetes release documentation", self.workflow)
        self.assertIn("docs/kubernetes/README.md", self.workflow)
        self.assertIn("The current release is", self.workflow)
        self.assertIn("qualification boundary is:", self.workflow)
        self.assertIn("| Product version", self.workflow)
        self.assertIn("| Helm chart version", self.workflow)
        self.assertIn("| Git tag", self.workflow)
        self.assertIn("| OCI chart", self.workflow)

    def test_release_images_include_upstream_provenance(self):
        repository_label = (
            "io.github.szymczag.hangar.upstream.repository="
            "${{ needs.setup.outputs.upstream_repository }}"
        )
        revision_label = (
            "io.github.szymczag.hangar.upstream.revision="
            "${{ needs.setup.outputs.upstream_revision }}"
        )
        self.assertEqual(self.workflow.count(repository_label), 2)
        self.assertEqual(self.workflow.count(revision_label), 2)

    def test_product_version_is_embedded_in_runtime_images(self):
        self.assertIn("APP_VERSION=${{ needs.setup.outputs.version }}", self.workflow)
        api_dockerfile = API_DOCKERFILE_PATH.read_text(encoding="utf-8")
        live_dockerfile = LIVE_DOCKERFILE_PATH.read_text(encoding="utf-8")
        self.assertIn("ARG APP_VERSION", api_dockerfile)
        self.assertIn("ENV APP_VERSION=${APP_VERSION}", api_dockerfile)
        self.assertIn("ARG APP_VERSION", live_dockerfile)
        self.assertIn("ENV APP_VERSION=${APP_VERSION}", live_dockerfile)

    def test_the_api_image_ships_the_migrations_lockfile_beside_manage_py(self):
        # makemigrations reads it from the parent of BASE_DIR (/code/plane), so
        # `makemigrations --check` in the image failed without it.
        api_dockerfile = API_DOCKERFILE_PATH.read_text(encoding="utf-8")
        self.assertIn("WORKDIR /code\n", api_dockerfile)
        self.assertIn("COPY migrations_lockfile.txt migrations_lockfile.txt\n", api_dockerfile)
        self.assertTrue((API_DOCKERFILE_PATH.parent / "migrations_lockfile.txt").is_file())
        command = (API_DOCKERFILE_PATH.parent / "plane/db/management/commands/makemigrations.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('LOCKFILE = Path(settings.BASE_DIR).parent / "migrations_lockfile.txt"', command)

    def test_stable_promotion_happens_after_release_creation(self):
        release_position = self.workflow.index("gh release create")
        promotion_position = self.workflow.index("docker buildx imagetools create")
        self.assertLess(release_position, promotion_position)

    def test_release_job_can_push_the_stable_tags(self):
        # Prereleases never reach the promotion step, so only the first stable
        # release would find out that a read-only token cannot move `stable`.
        release = self.workflow.split("\n  release:\n", maxsplit=1)[1]
        self.assertIn("docker buildx imagetools create", release)
        self.assertIn("      packages: write\n", release)
        self.assertNotIn("      packages: read\n", release)

    def test_release_chart_is_immutable_and_qualified_before_publication(self):
        self.assertIn(
            'reject_existing_image_tag "ghcr.io/szymczag/charts/hangar:${VERSION#v}"',
            self.workflow,
        )
        prepare_position = self.workflow.index(
            'charts/hangar/scripts/prepare-release.sh "$chart_dir" "$VERSION"'
        )
        qualification_position = self.workflow.index(
            'charts/hangar/tests/e2e-kind.sh "$CHART_PACKAGE"'
        )
        publication_position = self.workflow.index(
            'helm push "$CHART_PACKAGE" oci://ghcr.io/szymczag/charts 2>&1'
        )
        self.assertLess(prepare_position, qualification_position)
        self.assertLess(qualification_position, publication_position)

    def test_release_chart_qualification_does_not_wait_for_aio(self):
        chart = self.workflow.split("  chart:", maxsplit=1)[1].split(
            "  verify_publication:", maxsplit=1
        )[0]
        self.assertIn("needs: [setup, signing_tools, components]", chart)
        self.assertNotIn("needs: [setup, signing_tools, components, aio]", chart)

    def test_stable_releases_qualify_the_compose_upgrade_before_publication(self):
        job = self.workflow.split("\n  compose_upgrade:\n", maxsplit=1)[1].split(
            "\n  chart:\n", maxsplit=1
        )[0]
        self.assertIn(
            "    if: needs.setup.outputs.is_release == 'true' && "
            "needs.setup.outputs.is_prerelease != 'true'\n",
            job,
        )
        self.assertIn("    needs: [setup, components, aio]\n", job)
        self.assertIn("    permissions:\n      contents: read\n", job)
        self.assertIn("    uses: ./.github/workflows/compose-upgrade.yml\n", job)
        self.assertIn("      to_image_tag: ${{ needs.setup.outputs.version }}\n", job)

        verify = self.workflow.split("\n  verify_publication:\n", maxsplit=1)[1].split(
            "\n  release:\n", maxsplit=1
        )[0]
        self.assertIn("    needs: [setup, components, aio, chart, compose_upgrade]\n", verify)
        self.assertIn("COMPOSE_UPGRADE_RESULT: ${{ needs.compose_upgrade.result }}", verify)
        self.assertIn("IS_PRERELEASE: ${{ needs.setup.outputs.is_prerelease }}", verify)
        self.assertIn(
            'if [[ "$IS_RELEASE" == "true" && "$IS_PRERELEASE" != "true" ]]; then\n'
            "            expected_compose_upgrade_result=success",
            verify,
        )
        self.assertIn(
            'if [[ "$COMPOSE_UPGRADE_RESULT" != "$expected_compose_upgrade_result" ]]; then',
            verify,
        )
        # The GitHub Release waits for verify_publication.
        self.assertIn("needs: [setup, signing_tools, verify_publication, chart]", self.release_job())

    def test_prereleases_still_publish_the_github_release(self):
        # compose_upgrade is skipped for a prerelease; a job without a status
        # function is skipped when any job it depends on was skipped, so the
        # release job must use always() and check each needed result itself.
        release = self.release_job()
        self.assertIn("      always() &&\n", release)
        self.assertIn("      needs.setup.outputs.is_release == 'true' &&\n", release)
        for job in ("setup", "signing_tools", "verify_publication", "chart"):
            self.assertIn(f"needs.{job}.result == 'success'", release)
        self.assertNotIn("    if: needs.setup.outputs.is_release == 'true'\n", release)

    def test_release_chart_is_signed_and_attached_as_evidence(self):
        self.assertIn('cosign sign --yes "$chart_ref"', self.workflow)
        self.assertIn('cosign verify \\', self.workflow)
        self.assertIn(
            'helm pull oci://ghcr.io/szymczag/charts/hangar --version "${VERSION#v}"',
            self.workflow,
        )
        self.assertIn("chart-oci-digest.txt", self.workflow)
        self.assertIn('> "${chart_package}.sha256"', self.workflow)

    def test_release_asset_staging_can_authenticate_to_ghcr(self):
        stage_assets = self.workflow.split(
            "      - name: Stage release assets", maxsplit=1
        )[1].split("      - name: Generate release notes", maxsplit=1)[0]
        self.assertIn(
            "          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}", stage_assets
        )
        self.assertIn(
            'printf \'%s\' "$GITHUB_TOKEN" | helm registry login', stage_assets
        )

    def release_job(self) -> str:
        return self.workflow.split("\n  release:\n", maxsplit=1)[1]

    def release_step(self, name: str) -> str:
        return self.release_job().split(f"      - name: {name}\n", maxsplit=1)[1].split(
            "      - name: ", maxsplit=1
        )[0]

    def test_release_digests_are_resolved_once_and_shared(self):
        stage_assets = self.release_step("Stage release assets")
        notes = self.release_step("Generate release notes from published evidence")
        self.assertEqual(self.release_job().count("release_evidence.py resolve"), 1)
        self.assertIn("--digests-output release-digests.json", stage_assets)
        self.assertIn("--digests release-digests.json", notes)
        self.assertNotIn("imagetools inspect", notes)
        self.assertNotIn("imagetools inspect", stage_assets)

    def test_release_compose_is_pinned_by_digest_not_by_tag(self):
        stage_assets = self.release_step("Stage release assets")
        self.assertIn("release_evidence.py pin-compose", stage_assets)
        self.assertIn("--compose release-assets/docker-compose.yml", stage_assets)
        self.assertNotIn("sed -i", stage_assets)
        self.assertNotIn("APP_RELEASE:-", self.workflow)
        copy_position = stage_assets.index("cp deployments/cli/community/docker-compose.yml")
        self.assertLess(copy_position, stage_assets.index("release_evidence.py pin-compose"))

    def test_release_publishes_manifest_and_sboms(self):
        stage_assets = self.release_step("Stage release assets")
        self.assertIn("release_evidence.py sboms", stage_assets)
        self.assertIn("--output-dir release-assets", stage_assets)
        self.assertIn("release_evidence.py manifest", stage_assets)
        self.assertIn("--output release-assets/release-manifest.json", stage_assets)
        self.assertIn('--chart-digest "$CHART_DIGEST"', stage_assets)
        self.assertIn("--upstream-base UPSTREAM_BASE.json", stage_assets)
        # The manifest hashes the chart package, so it must be pulled first.
        self.assertLess(
            stage_assets.index("helm pull"), stage_assets.index("release_evidence.py manifest")
        )

    def test_release_checksums_are_signed_and_verified_before_publication(self):
        release = self.release_job()
        self.assertIn("      id-token: write\n", release.split("    steps:", maxsplit=1)[0])
        self.assertIn("needs: [setup, signing_tools, verify_publication, chart]", release)
        self.assertNotIn("environment:", release.split("    steps:", maxsplit=1)[0])

        sign = self.release_step("Sign release checksums")
        identity = (
            "https://github.com/szymczag/hangar/.github/workflows/build-branch.yml"
            "@refs/tags/${GIT_TAG}"
        )
        self.assertIn(f'certificate_identity="{identity}"', sign)
        self.assertIn("release_evidence.py checksums --directory release-assets", sign)
        self.assertIn("cosign sign-blob --yes", sign)
        self.assertIn("--bundle release-assets/SHA256SUMS.sigstore.json", sign)
        self.assertIn("cosign verify-blob", sign)
        self.assertIn('--certificate-identity "$certificate_identity"', sign)
        self.assertIn(
            '--certificate-oidc-issuer "https://token.actions.githubusercontent.com"', sign
        )
        self.assertIn("sha256sum --check --strict SHA256SUMS", sign)
        self.assertLess(sign.index("checksums --directory"), sign.index("cosign sign-blob"))
        self.assertLess(sign.index("cosign sign-blob"), sign.index("cosign verify-blob"))

        restore_position = release.index("name: Restore verified Cosign")
        stage_position = release.index("name: Stage release assets")
        sign_position = release.index("name: Sign release checksums")
        create_position = release.index("name: Create GitHub Release")
        self.assertLess(restore_position, sign_position)
        self.assertLess(stage_position, sign_position)
        self.assertLess(sign_position, create_position)

    def test_only_publication_and_release_jobs_request_oidc_tokens(self):
        jobs = self.workflow.split("\njobs:\n", maxsplit=1)[1]
        parts = re.split(r"^  ([a-z_]+):\n", jobs, flags=re.MULTILINE)[1:]
        bodies = dict(zip(parts[::2], parts[1::2]))
        oidc_jobs = [name for name, body in bodies.items() if "id-token: write" in body]
        self.assertEqual(oidc_jobs, ["components", "aio", "chart", "release"])

    def test_images_are_built_once_and_pushed_by_the_retrying_step(self):
        self.assertNotRegex(self.workflow, r"(?m)^ +push: true$")
        builds = self.workflow.split("      - name: Build image\n")[1:]
        self.assertEqual(len(builds), 2)
        for build in builds:
            steps = build.split("\n      - name: ")
            self.assertIn(
                "outputs: type=oci,dest=${{ runner.temp }}/image,tar=false\n", steps[0]
            )
            self.assertTrue(steps[1].startswith("Publish image\n"))
            self.assertIn("          provenance: mode=max\n", steps[0])
            self.assertIn("          sbom: true", steps[0].splitlines())
            self.assertIn("DIGEST: ${{ steps.build.outputs.digest }}\n", steps[1])
            self.assertIn("IS_RELEASE: ${{ needs.setup.outputs.is_release }}\n", steps[1])
            self.assertIn(
                'push-image.sh "$RUNNER_TEMP/image" "$DIGEST" '
                '"$IMAGE:$PRIMARY_TAG" "$IMAGE:$SHA_TAG"',
                steps[1],
            )

    def test_every_release_build_refreshes_alpine_packages(self):
        # The apk upgrade layer is cached across runs; a per-run value busts it
        # so each release ships the Alpine fixes available when it is built.
        build_steps = self.workflow.split("uses: docker/build-push-action@")[1:]
        self.assertEqual(len(build_steps), 2)
        for step in build_steps:
            build_args = step.split("          build-args: |\n", maxsplit=1)[1].split(
                "          labels: |", maxsplit=1
            )[0]
            self.assertIn(
                "APK_SECURITY_PATCH=${{ github.run_id }}-${{ github.run_attempt }}",
                build_args,
            )


if __name__ == "__main__":
    unittest.main()
