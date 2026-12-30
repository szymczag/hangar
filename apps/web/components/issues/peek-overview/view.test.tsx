// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { PlaneToastProvider, setToast } from "@plane/blocks/toast";
import type { TIssueOperations } from "../issue-detail";
import { IssueView } from "./view";

/** Escape closes the peek, but not from behind a dialog. The dialog and the messages are the real ones. */

const setPeekIssue = vi.hoisted(() => vi.fn());

vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({ setPeekIssue, isAnyModalOpen: false, issue: { getIssueById: () => undefined } }),
}));
// The peek is still loading here, so none of its content is drawn.
vi.mock("../issue-detail-widgets", () => ({ IssueDetailWidgets: () => null }));
vi.mock("./deferred-content", () => ({ deferredPeekContent: {} }));
vi.mock("@plane/blocks/deferred-module", () => ({
  DeferredModuleError: () => null,
  useDeferredModule: () => ({ module: undefined, hasFailed: false }),
}));
vi.mock("./header", () => ({ IssuePeekOverviewHeader: () => null }));
vi.mock("./properties", () => ({ PeekOverviewProperties: () => null }));

const renderPeek = (isDialogOpen = false) =>
  render(
    <PlaneToastProvider>
      <IssueView
        workspaceSlug="acme"
        projectId="project"
        issueId="one"
        isLoading
        is_archived={false}
        issueOperations={{} as TIssueOperations}
      />
      <Dialog open={isDialogOpen}>
        <DialogContent size="md">dialog</DialogContent>
      </Dialog>
    </PlaneToastProvider>
  );

const pressEscape = () => fireEvent.keyDown(document.body, { key: "Escape" });

beforeAll(() => {
  Object.assign(Element.prototype, { getAnimations: () => [] });
});

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(cleanup);

it("closes the peek", () => {
  renderPeek();
  pressEscape();
  expect(setPeekIssue).toHaveBeenCalledWith(undefined);
});

it("keeps the peek behind an open dialog", async () => {
  renderPeek(true);
  await screen.findByRole("dialog");
  pressEscape();
  expect(setPeekIssue).not.toHaveBeenCalled();
});

it.each([
  ["success", "dialog"],
  ["warning", "alertdialog"],
  ["error", "alertdialog"],
] as const)("closes the peek while a message is shown: %s, role %s", async (type, role) => {
  renderPeek();
  act(() => {
    setToast({ type, title: `Saved ${type}` });
  });
  // Errors and warnings are hidden from the tree: a separate region announces them.
  expect((await screen.findByRole(role, { hidden: true })).textContent).toContain(`Saved ${type}`);
  pressEscape();
  expect(setPeekIssue).toHaveBeenCalledWith(undefined);
});
