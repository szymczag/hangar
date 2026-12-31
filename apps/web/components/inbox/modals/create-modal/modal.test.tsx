// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RefObject } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EditorRefApi } from "@plane/editor";
import { InboxIssueCreateModalRoot } from "./modal";

/** The real dialog around the real title: what Escape and Discard do to typed text. */

const mocks = vi.hoisted(() => ({ editor: null as EditorRefApi | null }));

vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@/hooks/store/use-project-inbox", () => ({ useProjectInbox: () => ({}) }));
vi.mock("@/hooks/store/use-workspace", () => ({ useWorkspace: () => ({ getWorkspaceBySlug: () => ({ id: "w" }) }) }));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => ({}) }));
vi.mock("@/hooks/use-platform-os", () => ({ usePlatformOS: () => ({ isMobile: false }) }));
vi.mock("@/services/file.service", () => ({ FileService: vi.fn() }));
vi.mock("./issue-description", () => ({
  InboxIssueDescription: ({ editorRef }: { editorRef: RefObject<EditorRefApi | null> }) => {
    editorRef.current = mocks.editor;
    return null;
  },
}));
vi.mock("./issue-properties", () => ({ InboxIssueProperties: () => null }));

const editor = (isReady: boolean) => ({ isEditorReadyToDiscard: () => isReady }) as EditorRefApi;
const onClose = vi.fn();
const openAndType = async () => {
  await act(async () => {
    render(
      <InboxIssueCreateModalRoot workspaceSlug="acme" projectId="project" modalState handleModalClose={onClose} />
    );
  });
  const title = screen.getByPlaceholderText<HTMLInputElement>("title");
  fireEvent.change(title, { target: { value: "Typed" } });
  return title;
};

beforeEach(() => {
  mocks.editor = editor(true);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it.each(["in the title", "outside the fields"])("keeps the dialog and the title on Escape %s", async (place) => {
  const title = await openAndType();
  fireEvent.keyDown(place === "in the title" ? title : document.body, { key: "Escape" });
  expect(onClose).not.toHaveBeenCalled();
  expect(title.value).toBe("Typed");
});

it.each([
  ["closes on Discard", () => editor(true), 1],
  ["closes on Discard while the editor is not there yet", () => null, 1],
  ["stays open on Discard while the editor is busy", () => editor(false), 0],
])("%s", async (_name, current, times) => {
  mocks.editor = current();
  await openAndType();
  fireEvent.click(screen.getByRole("button", { name: "discard" }));
  expect(onClose).toHaveBeenCalledTimes(times);
});
