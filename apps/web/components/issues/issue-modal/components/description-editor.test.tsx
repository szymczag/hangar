// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useForm } from "react-hook-form";
import { afterEach, describe, expect, it, vi } from "vitest";
import { deferModule } from "@plane/blocks/deferred-module";
import type { TDeferredModule } from "@plane/blocks/deferred-module";
import type { EditorRefApi } from "@plane/editor";
import type { TIssue } from "@plane/types";
import { IssueDescriptionEditor } from "./description-editor";

const mocks = vi.hoisted(() => ({ deferred: undefined as TDeferredModule<unknown> | undefined }));

vi.mock("@/components/editor/rich-text/deferred", () => ({
  get deferredRichTextEditor() {
    return mocks.deferred;
  },
}));
vi.mock("@/components/core/modals/gpt-assistant-popover", () => ({ GptAssistantPopover: () => null }));
vi.mock("@/hooks/store/use-editor-asset", () => ({ useEditorAsset: () => ({}) }));
vi.mock("@/hooks/store/use-instance", () => ({ useInstance: () => ({ config: {} }) }));
vi.mock("@/hooks/store/use-workspace", () => ({ useWorkspace: () => ({ getWorkspaceBySlug: () => ({ id: "w" }) }) }));
vi.mock("@/services/workspace.service", () => ({ WorkspaceService: vi.fn() }));
vi.mock("@/services/ai.service", () => ({ AIService: vi.fn() }));

const onClose = vi.fn();

function Dialog() {
  const { control } = useForm<TIssue>();
  const editorRef = useRef<EditorRefApi | null>(null);
  const submitBtnRef = useRef<HTMLButtonElement | null>(null);
  return (
    <IssueDescriptionEditor
      control={control}
      isDraft={false}
      issueName=""
      issueId={undefined}
      descriptionHtmlData="<p></p>"
      editorRef={editorRef}
      submitBtnRef={submitBtnRef}
      gptAssistantModal={false}
      workspaceSlug="acme"
      projectId="project"
      handleFormChange={() => {}}
      handleDescriptionHTMLDataChange={() => {}}
      setGptAssistantModal={() => {}}
      handleGptAssistantClose={() => {}}
      onAssetUpload={() => {}}
      onClose={onClose}
    />
  );
}

const openDialog = () => {
  let request: { resolve: (module: unknown) => void; reject: (error: Error) => void } | undefined;
  mocks.deferred = deferModule(() => new Promise((resolve, reject) => (request = { resolve, reject })));
  render(<Dialog />);
  return {
    loads: () => act(async () => request?.resolve({ RichTextEditor: () => <p>editor</p> })),
    fails: () => act(async () => request?.reject(new Error("gone"))),
  };
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  onClose.mockReset();
});

describe("IssueDescriptionEditor while the editor's code is on its way", () => {
  it("shows a named loading state, then the editor", async () => {
    const code = openDialog();
    expect(screen.getByRole("status").textContent).not.toBe("");
    await code.loads();
    screen.getByText("editor");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("closes on Escape pressed outside the fields: there is no text in the editor yet", () => {
    openDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("says so in place when the code does not load, and still closes on Escape pressed outside the fields", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const code = openDialog();
    await code.fails();
    screen.getByRole("alert");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
