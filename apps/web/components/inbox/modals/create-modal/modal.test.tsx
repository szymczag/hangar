// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RefObject } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { EditorRefApi } from "@plane/editor";
import { InboxIssueCreateModalRoot } from "./modal";

/** The real dialog around the real title: what Escape and Discard do to typed text. */

vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@/hooks/store/use-project-inbox", () => ({ useProjectInbox: () => ({}) }));
vi.mock("@/hooks/store/use-workspace", () => ({ useWorkspace: () => ({ getWorkspaceBySlug: () => ({ id: "w" }) }) }));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => ({}) }));
vi.mock("@/hooks/use-platform-os", () => ({ usePlatformOS: () => ({ isMobile: false }) }));
vi.mock("@/services/file.service", () => ({ FileService: vi.fn() }));
vi.mock("./issue-description", () => ({
  InboxIssueDescription: ({ editorRef }: { editorRef: RefObject<EditorRefApi | null> }) => {
    editorRef.current = { isEditorReadyToDiscard: () => true } as EditorRefApi;
    return null;
  },
}));
vi.mock("./issue-properties", () => ({ InboxIssueProperties: () => null }));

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

it("closes on Discard", async () => {
  await openAndType();
  fireEvent.click(screen.getByRole("button", { name: "discard" }));
  expect(onClose).toHaveBeenCalledTimes(1);
});
