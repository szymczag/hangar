// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Source-shape contract for moving a workspace draft to a project, and for
// creating a work item, with its custom property values.
//
// A draft is not a work item. The property-values endpoint looks the id up as a
// work item and answers 404 for a draft, and the move dialog used to write the
// values under the draft's id before converting, so every move failed. Writing
// them in a second call after the conversion fixed that but could still leave a
// work item without its required values when that call failed. The values now
// travel inline in the create and move requests, and the server writes them
// with the work item in one transaction.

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
const base = read("apps/web/components/issues/issue-modal/base.tsx");
const draftLayout = read("apps/web/components/issues/issue-modal/draft-issue-layout.tsx");
const discard = read("apps/web/components/issues/confirm-issue-discard.tsx");

function moveHandler() {
  const handler = form.match(/const handleMoveToProjects = async \(\) => \{[\s\S]*?\n {2}\};/);
  assert.ok(handler, "handleMoveToProjects is missing from the issue modal form");
  return handler[0];
}

test("the move dialog sends the property values inline with the conversion", () => {
  const handler = moveHandler();
  assert.match(handler, /moveWorkspaceDraftToProject\(/, "the move must go through moveWorkspaceDraftToProject");
  assert.match(
    handler,
    /const propertyValues = await getPropertyValuesBundle\(\{[\s\S]*?issueTypeId: formValues\.type_id,/,
    "the bundle must follow the type the dialog converts to"
  );
  assert.match(handler, /moveWorkspaceDraftToProject\(\{[\s\S]*?propertyValues,/, "the bundle must go with the move");
  assert.doesNotMatch(
    handler,
    /handleCreateUpdatePropertyValues/,
    "no second write after the conversion: it could leave a work item without its required values"
  );
  assert.doesNotMatch(handler, /issueId: data\.id/, "property values must never be written under the draft's id");
});

test("the create dialog sends the property values inline with a new work item", () => {
  const handler = base.match(/const handleCreateIssue = async \([\s\S]*?\n {2}\};/);
  assert.ok(handler, "handleCreateIssue is missing from the issue modal");
  const body = handler[0];
  assert.match(body, /const createsWorkItem = !is_draft_issue && !isDraft;/, "a draft keeps no property values");
  assert.match(
    body,
    /withInlinePropertyValues\(\s*payload,\s*await getPropertyValuesBundle\(/,
    "the create body must carry the bundle"
  );
  assert.match(body, /createIssue\(payload\.project_id, createPayload\)/, "the store create must send the bundle");
  assert.match(
    body,
    /projectIssues\.createIssue\(workspaceSlug\.toString\(\), payload\.project_id, createPayload\)/,
    "the project store create must send the bundle"
  );
  assert.match(body, /draftIssues\.createIssue\(workspaceSlug\.toString\(\), payload\)/, "a draft is sent without it");
  assert.doesNotMatch(body, /handleCreateUpdatePropertyValues/, "no second write after the work item exists");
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

test("saving a draft with property values typed says they are not kept", () => {
  // The create dialog's "Save to Drafts" (discard prompt and save-and-close).
  assert.match(
    draftLayout,
    /note=\{dropsPropertyValues \? t\("workspace_draft_issues\.properties_not_kept"\) : undefined\}/,
    "the save-to-drafts prompt must carry the note when values were typed"
  );
  assert.match(
    discard,
    /\{note && <DialogDescription>\{note\}<\/DialogDescription>\}/,
    "the prompt must render the note"
  );
  assert.match(
    draftLayout,
    /dropsPropertyValues\s*\?\s*\{\s*type: "warning",[\s\S]*?properties_not_kept/,
    "a draft saved with values typed must end in a warning, not a plain success"
  );
  assert.doesNotMatch(draftLayout, /handleCreateUpdatePropertyValues/, "a draft has no property values to write");
  // Update in the move dialog saves the draft.
  assert.match(
    base,
    /if \(isDraft && hasEnteredPropertyValues\(issuePropertyValues\)\) \{[\s\S]*?properties_not_kept/,
    "updating a draft with values typed must warn that they are not kept"
  );
  // Plain draft dialogs show no properties panel at all.
  assert.match(form, /\{\(!isDraft \|\| moveToIssue\) && \(\s*<WorkItemModalAdditionalProperties/);
});

test("a refused move says why", () => {
  assert.match(moveHandler(), /\(getPropertyValuesErrorMessage\(error\) \?\?/);
});

test("a draft changed during the move gets its own message, not the generic failure", () => {
  const handler = moveHandler();
  assert.match(
    handler,
    /isDraftChangedError\(error\)\s*\?\s*t\("workspace_draft_issues\.toasts\.moved\.changed"\)/,
    "a 409 from draft-to-issue must tell the user to reload the draft"
  );
});
