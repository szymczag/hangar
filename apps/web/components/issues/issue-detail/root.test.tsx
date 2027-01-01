/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { initPromise } from "@plane/i18n";
import type { TIssueOperations } from "./root";
import { IssueDetailRoot } from "./root";

const state = vi.hoisted(() => ({
  operations: undefined as TIssueOperations | undefined,
  setToast: vi.fn(),
  updateIssue: vi.fn(),
  removeIssue: vi.fn(),
}));

vi.mock("@plane/blocks/toast", () => ({ setToast: state.setToast, setPromiseToast: vi.fn() }));
vi.mock("@/components/common/empty-state", () => ({ EmptyState: () => null }));
vi.mock("@/hooks/store/use-app-theme", () => ({ useAppTheme: () => ({}) }));
vi.mock("@/hooks/store/use-issues", () => ({ useIssues: () => ({ issues: {} }) }));
vi.mock("@/hooks/store/user", () => ({ useUserPermissions: () => ({ allowPermissions: () => true }) }));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({
    issue: { getIssueById: () => ({ id: "i1" }) },
    updateIssue: state.updateIssue,
    removeIssue: state.removeIssue,
  }),
}));
vi.mock("../peek-overview", () => ({ IssuePeekOverview: () => null }));
vi.mock("./sidebar", () => ({ IssueDetailsSidebar: () => null }));
vi.mock("./main-content", () => ({
  IssueMainContent: (props: { issueOperations: TIssueOperations }) => {
    state.operations = props.issueOperations;
    return null;
  },
}));

/** The real locale files: `issue.label` is a plural and renders its raw ICU source without a count. */
describe("work item toasts", () => {
  beforeAll(() => initPromise);
  beforeEach(() => {
    vi.resetAllMocks();
    vi.spyOn(console, "log").mockImplementation(() => {});
    renderToStaticMarkup(<IssueDetailRoot workspaceSlug="acme" projectId="p1" issueId="i1" />);
  });

  const message = () => (state.setToast.mock.calls[0][0] as { message: string }).message;

  it("names the work item when an update fails", async () => {
    state.updateIssue.mockRejectedValue(new Error("offline"));
    await state.operations?.update("acme", "p1", "i1", {});
    expect(message()).toBe("Work item update failed");
  });

  it("names the work item when it is deleted", async () => {
    await state.operations?.remove("acme", "p1", "i1");
    expect(message()).toBe("Work item deleted successfully");
  });

  it("names the work item when deleting fails", async () => {
    state.removeIssue.mockRejectedValue(new Error("offline"));
    await state.operations?.remove("acme", "p1", "i1");
    expect(message()).toBe("Work item delete failed");
  });
});
