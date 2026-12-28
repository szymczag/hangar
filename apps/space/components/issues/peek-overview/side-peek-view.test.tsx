// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { deferModule } from "@plane/blocks/deferred-module";
import type { TDeferredModule } from "@plane/blocks/deferred-module";
import type { IIssue } from "@/types/issue";
import { SidePeekView } from "./side-peek-view";

const content = vi.hoisted(() => ({ deferred: undefined as TDeferredModule<unknown> | undefined }));

vi.mock("./deferred-content", () => ({
  get peekContent() {
    return content.deferred;
  },
}));
vi.mock("./header", () => ({ PeekOverviewHeader: () => <button type="button">Close</button> }));
vi.mock("./issue-properties", () => ({ PeekOverviewIssueProperties: () => <p>properties</p> }));
vi.mock("@/hooks/store/publish", () => ({ usePublish: () => ({ canComment: true }) }));

const parts = {
  PeekOverviewIssueActivity: () => <p>comments</p>,
  PeekOverviewIssueDetails: () => <p>description</p>,
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const openPeek = () => {
  let request: { resolve: (module: unknown) => void; reject: (error: Error) => void } | undefined;
  content.deferred = deferModule(() => new Promise((resolve, reject) => (request = { resolve, reject })));
  render(<SidePeekView anchor="board" handleClose={() => {}} issueDetails={{ id: "item" } as IIssue} />);
  return {
    loads: () => act(async () => request?.resolve(parts)),
    fails: () => act(async () => request?.reject(new Error("gone"))),
  };
};

describe("SidePeekView while the editor's code is on its way", () => {
  it("shows the header and a named loading state, then the work item", async () => {
    const code = openPeek();
    screen.getByRole("button", { name: "Close" });
    expect(screen.getByRole("status").textContent).not.toBe("");
    expect(screen.queryByText("description")).toBeNull();

    await code.loads();
    screen.getByText("description");
    screen.getByText("comments");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says so in the panel when the code does not load, and can still be closed", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const code = openPeek();
    await code.fails();
    screen.getByRole("alert");
    screen.getByRole("button", { name: "Close" });
    expect(screen.queryByRole("status")).toBeNull();
  });
});
