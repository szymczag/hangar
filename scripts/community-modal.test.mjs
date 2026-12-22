// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const content = JSON.parse(
  readFileSync(new URL("../apps/web/ce/components/license/modal/community-modal-content.json", import.meta.url), "utf8")
);
/** Strip the tag's leading `v`, which only the running version carries. */
const strip = (value) => value.replace(/^v/, "");

const generated = readFileSync(
  new URL("../apps/web/ce/components/license/release-notes.generated.ts", import.meta.url),
  "utf8"
);

test("describes Hangar capabilities without advertising upstream plans", () => {
  const copy = JSON.stringify(content);

  // The dialog used to carry this guarantee in a headline above a check-marked
  // feature grid. The grid is gone -- it read like a pricing page and, being a
  // hand-maintained list, could not track what the build actually contained.
  // The guarantee itself moved into the description and still has to be there.
  assert.match(content.description, /no paid tier/i);
  assert.match(content.description, /Every capability in this build is included/);
  assert.doesNotMatch(copy, /upgrade to|unlock|Plane (?:Pro|Business|Enterprise)/i);
});

test("keeps the upstream relationship explicit", () => {
  assert.match(content.attribution, /independent, community-maintained fork/);
  assert.match(content.attribution, /not affiliated with, endorsed by, or supported by/);
  assert.match(content.attribution, /commercial products are separate offerings/);
});

test("the bundled release notes do not become a sales pitch", () => {
  // The highlights are generated from docs/releases, which is prose somebody
  // writes by hand. The same rule that governs the dialog's own copy applies.
  assert.doesNotMatch(generated, /upgrade to|unlock|Plane (?:Pro|Business|Enterprise)/i);
});

test("the release notes are bundled rather than fetched", () => {
  const modal = readFileSync(
    new URL("../apps/web/ce/components/license/modal/community-modal.tsx", import.meta.url),
    "utf8"
  );

  assert.match(modal, /from "\.\.\/release-notes\.generated"/, "notes must come from the generated module");
  // Guards the reason the notes were bundled in the first place: opening this
  // dialog must not reach off-instance for anything.
  assert.doesNotMatch(modal, /fetch\(|useSWR|axios/, "the dialog must not request anything when it opens");
});

test("notes from a different build are not shown as though they were this one", () => {
  const modal = readFileSync(
    new URL("../apps/web/ce/components/license/modal/community-modal.tsx", import.meta.url),
    "utf8"
  );

  assert.match(
    modal,
    /sameVersion\(RELEASE_NOTES\.version, version\) \? RELEASE_NOTES\.highlights : \[\]/,
    "highlights must be gated on the bundled version matching the running one"
  );
});

test("the gate actually matches the version the API reports", () => {
  // The two sides spell the version differently and always have: the release
  // file is `hangar-v<version>.md`, so the generator yields "0.1.0-rc.41",
  // while APP_VERSION carries the tag's leading `v`. Compared raw, the gate was
  // permanently false and the highlights were silently off in EVERY build --
  // which is exactly what shipped in rc.41. The previous test passed anyway,
  // because it only ever checked each side in isolation.
  const bundled = /"?version"?:\s*"([^"]+)"/.exec(generated)?.[1];
  assert.ok(bundled, "the generated module must carry a version");

  assert.equal(
    strip(bundled),
    strip(`v${bundled}`),
    "the comparison must ignore the leading v that only the running version carries"
  );

  // And the component must not go back to comparing them raw.
  const modal = readFileSync(
    new URL("../apps/web/ce/components/license/modal/community-modal.tsx", import.meta.url),
    "utf8"
  );
  assert.doesNotMatch(
    modal,
    /RELEASE_NOTES\.version === version/,
    "a raw === between the bundled and running versions can never be true"
  );
  assert.match(modal, /replace\(\/\^v\/, ""\)/, "the leading v must be stripped before comparing");
});

test("a highlight that wraps across lines is still picked up", async () => {
  // The lead-ins are hand-written prose, so the long ones wrap. Matching only
  // single-line ones dropped exactly those -- and the longest tend to be the
  // most important -- with nothing to show that anything was missing.
  const { latestReleaseNotes } = await import("./generate-release-notes.mjs");
  const { mkdtempSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");

  const dir = mkdtempSync(join(tmpdir(), "release-notes-"));
  writeFileSync(
    join(dir, "hangar-v9.9.9.md"),
    [
      "## Security and privacy",
      "",
      "**One line.** Body.",
      "",
      "**A lead-in long enough that it wraps onto",
      "a second line before it closes.** Body.",
      "",
    ].join("\n")
  );

  const { highlights } = latestReleaseNotes(dir);
  assert.deepEqual(highlights, [
    "One line.",
    "A lead-in long enough that it wraps onto a second line before it closes.",
  ]);
});

test("the dialog names the commit of the upstream release tag, not the merge base", async () => {
  // A release absorbed by assessment leaves `revision` at the last upstream
  // commit in Hangar's history (v1.4.0), so 0.9.8 and 0.9.9 showed
  // "Built on Plane 1.5.2 (917b23a6)": 1.5.2 with the commit of 1.4.0.
  const { upstreamBase } = await import("./generate-release-notes.mjs");
  const { mkdtempSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");

  const dir = mkdtempSync(join(tmpdir(), "upstream-base-"));
  const base = {
    repository: "https://github.com/makeplane/plane",
    revision: "917b23a6c16d93fc00cef67900eff2755e8b13f7",
    package_version: "1.5.2",
    package_revision: "15b99aa010c9b4657be8e3472deeb8f40dbc592c",
    synced_at: "2026-12-21",
  };
  writeFileSync(join(dir, "UPSTREAM_BASE.json"), JSON.stringify(base));
  assert.deepEqual(upstreamBase(dir), { version: "1.5.2", revision: "15b99aa0" });

  // Without the tag's commit the dialog names the release alone.
  delete base.package_revision;
  writeFileSync(join(dir, "UPSTREAM_BASE.json"), JSON.stringify(base));
  assert.deepEqual(upstreamBase(dir), { version: "1.5.2", revision: "" });
});

test("a release ranks above its own release candidates", async () => {
  // The first stable release sorted below its last candidate, so the dialog
  // kept showing the candidate's notes.
  const { compareVersions, latestReleaseNotes } = await import("./generate-release-notes.mjs");
  const { mkdtempSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");

  const sorted = ["0.1.0", "0.1.0-rc.9", "0.1.1-rc.1", "0.1.0-rc.72", "0.0.9"].toSorted(compareVersions);
  assert.deepEqual(sorted, ["0.0.9", "0.1.0-rc.9", "0.1.0-rc.72", "0.1.0", "0.1.1-rc.1"]);

  const dir = mkdtempSync(join(tmpdir(), "release-notes-"));
  for (const version of ["0.1.0-rc.72", "0.1.0"]) {
    writeFileSync(join(dir, `hangar-v${version}.md`), `## Security and privacy\n\n**From ${version}.** Body.\n`);
  }
  assert.equal(latestReleaseNotes(dir).version, "0.1.0");
});

test("the generated module is already in the shape the commit hook writes", async () => {
  // oxfmt puts an array on one line when it fits. The generator used to break
  // every array, so a release with one short highlight was collapsed by the
  // commit hook and `pnpm check` then reported the committed file as stale.
  // Checked with the oxfmt CLI, as the hook runs it, on files next to the real
  // one so that the same overrides apply.
  const { render } = await import("./generate-release-notes.mjs");
  const { execFileSync } = await import("node:child_process");
  const { mkdtempSync, rmSync, writeFileSync } = await import("node:fs");
  const { join, relative } = await import("node:path");
  const { fileURLToPath } = await import("node:url");

  const root = fileURLToPath(new URL("../", import.meta.url));
  const upstream = { version: "1.4.3", revision: "917b23a6" };
  const long =
    "Behaviour change: the v1 API returns a person's email address only to workspace members above guest and to that person.";
  const five = [
    "Sign-in attempts are rate limited per account.",
    "Uploads are checked against the declared type.",
    'The "about this build" dialog names the upstream base.',
    "Proxy headers are trusted only from the configured hops.",
    "Existing installs keep their settings on upgrade.",
  ];
  const cases = [
    { name: "one-short", highlights: ["Short headline."], line: '  highlights: ["Short headline."],' },
    { name: "one-long", highlights: [long], line: `    ${JSON.stringify(long)},` },
    { name: "five", highlights: five, line: "    'The \"about this build\" dialog names the upstream base.'," },
  ];

  const dir = mkdtempSync(join(root, "apps/web/ce/components/license/release-notes-test-"));
  try {
    const files = await Promise.all(
      cases.map(async ({ name, highlights, line }) => {
        const rendered = await render({ version: "9.9.9", highlights, upstream });
        assert.ok(rendered.split("\n").includes(line), `${name}: expected the line ${line}`);
        const file = join(dir, `${name}.generated.ts`);
        writeFileSync(file, rendered);
        return relative(root, file);
      })
    );
    // Throws, with oxfmt's list of files, when it would rewrite any of them.
    execFileSync(join(root, "node_modules/.bin/oxfmt"), ["--check", ...files], { cwd: root, stdio: "pipe" });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("the generator formats with every option of .oxfmtrc.json", async () => {
  const { formatterOptions } = await import("./generate-release-notes.mjs");
  const config = JSON.parse(readFileSync(new URL("../.oxfmtrc.json", import.meta.url), "utf8"));
  const { ignorePatterns: _ignored, overrides, ...topLevel } = config;

  const options = formatterOptions("apps/web/ce/components/license/release-notes.generated.ts");
  for (const key of Object.keys(topLevel)) assert.ok(key in options, `missing ${key}`);
  assert.ok(!("ignorePatterns" in options) && !("overrides" in options));
  // The apps/web override replaces the Tailwind stylesheet for this file.
  const web = overrides.find(({ files }) => files.includes("apps/web/**/*"));
  assert.deepEqual(options.sortTailwindcss, web.options.sortTailwindcss);
  // And an override for another path does not leak in.
  assert.equal(options.printWidth, topLevel.printWidth);
  assert.equal(formatterOptions("packages/codemods/src/index.ts").printWidth, 80);
});
