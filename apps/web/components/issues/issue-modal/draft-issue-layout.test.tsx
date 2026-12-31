// @vitest-environment jsdom
/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { TIssue } from "@plane/types";
import type { IssueFormProps } from "./form";
import { DraftIssueLayout } from "./draft-issue-layout";

const mocks = vi.hoisted(() => ({
  createDraft: vi.fn(),
  form: undefined as unknown,
  discard: undefined as unknown,
}));

vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme" }) }));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/context/use-issue-modal", () => ({ useIssueModal: () => ({ issuePropertyValues: {} }) }));
vi.mock("@/hooks/store/use-editor-asset", () => ({ useEditorAsset: () => ({ assetsUploadPercentage: {} }) }));
vi.mock("@/hooks/store/workspace-draft", () => ({
  useWorkspaceDraftIssues: () => ({ createIssue: mocks.createDraft }),
}));
vi.mock("./form", () => ({
  IssueFormRoot: (props: IssueFormProps) => {
    mocks.form = props;
    return null;
  },
}));
vi.mock("@/components/issues/confirm-issue-discard", () => ({
  ConfirmIssueDiscard: (props: { isOpen: boolean }) => {
    mocks.discard = props;
    return null;
  },
}));

afterEach(() => {
  cleanup();
  mocks.createDraft.mockReset();
});

const open = (created?: Partial<TIssue>, changesMade: Partial<TIssue> = { name: "Typed" }) => {
  const onClose = vi.fn();
  const props = { changesMade, created, onClose, onChange: () => {}, projectId: "project" };
  render(<DraftIssueLayout {...(props as unknown as React.ComponentProps<typeof DraftIssueLayout>)} />);
  return onClose;
};
const form = () => mocks.form as IssueFormProps & { handleDraftAndClose: () => void };

it("offers a draft of what was typed, but none of a work item that already exists", () => {
  const onClose = open();
  act(() => form().onClose());
  expect(mocks.discard).toMatchObject({ isOpen: true });
  expect(onClose).not.toHaveBeenCalled();
  cleanup();

  const onCloseCreated = open({ id: "new" });
  act(() => form().onClose());
  expect(mocks.discard).toMatchObject({ isOpen: false });
  expect(onCloseCreated).toHaveBeenCalledTimes(1);
  act(() => form().handleDraftAndClose());
  expect(mocks.createDraft).not.toHaveBeenCalled();
});

it("saves the draft in the project chosen in the form", async () => {
  mocks.createDraft.mockResolvedValue({ id: "draft", project_id: "chosen" });
  open(undefined, { name: "Typed", project_id: "chosen" });
  await act(() => (mocks.discard as { onConfirm: () => Promise<void> }).onConfirm());
  expect(mocks.createDraft).toHaveBeenCalledWith("acme", { name: "Typed", project_id: "chosen" });
});
