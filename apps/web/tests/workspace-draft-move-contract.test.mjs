// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Source-shape contract for moving a workspace draft to a project.
//
// A draft is not a work item. The property-values endpoint looks the id up as a
// work item and answers 404 for a draft, and the move dialog used to write the
// values under the draft's id before converting, so every move failed. These
// checks keep the values off the draft and on the work item the conversion
// returns.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../../../", import.meta.url));

function read(relativePath) {
  return readFileSync(path.join(repoRoot, relativePath), "utf8");
}

const form = read("apps/web/components/issues/issue-modal/form.tsx");
const provider = read("apps/web/components/issues/issue-modal/provider.tsx");
const modal = read("apps/web/components/issues/issue-modal/modal.tsx");

function moveHandler() {
  const handler = form.match(/const handleMoveToProjects = async \(\) => \{[\s\S]*?\n {2}\};/);
  assert.ok(handler, "handleMoveToProjects is missing from the issue modal form");
  return handler[0];
}

test("the move dialog converts through the helper and saves values against the new work item", () => {
  const handler = moveHandler();
  assert.match(handler, /moveWorkspaceDraftToProject\(/, "the move must go through moveWorkspaceDraftToProject");
  assert.match(
    handler,
    /savePropertyValues: \(\{ issueId, projectId: issueProjectId, issueTypeId \}\) =>\s*handleCreateUpdatePropertyValues\(\{\s*issueId,/,
    "property values must be written for the id the conversion returns"
  );
  assert.doesNotMatch(handler, /issueId: data\.id/, "property values must never be written under the draft's id");
  assert.doesNotMatch(handler, /isDraft: true/, "the post-conversion write targets a work item, not a draft");
});

test("required properties are checked before the draft is converted", () => {
  const handler = moveHandler();
  const validation = handler.indexOf("handlePropertyValuesValidation(");
  const move = handler.indexOf("moveWorkspaceDraftToProject(");
  assert.ok(validation !== -1 && validation < move, "validate the dialog's property values before converting");
});

test("the provider neither reads nor writes property values for a draft", () => {
  assert.match(modal, /isDraft=\{props\.isDraft\}/, "the modal must tell the provider it edits a draft");
  assert.match(
    provider,
    /if \(!workspaceSlug \|\| !issueId \|\| !projectId \|\| isDraft\) \{/,
    "the preload must not ask the work item endpoint for a draft's values"
  );
  assert.match(provider, /if \(targetIsDraft\) return;/, "a draft target must not be posted to the values endpoint");
});
