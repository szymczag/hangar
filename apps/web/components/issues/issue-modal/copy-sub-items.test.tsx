// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TIssue } from "@plane/types";
import { UploadRateLimitError } from "@/helpers/upload-rate-limit";
import { CreateUpdateIssueModalBase } from "./base";
import { IssueCopySubItems } from "./components/copy-sub-items";
import type { IssueFormProps } from "./form";

/**
 * "Make a copy" with the sub-work items of the source: when the dialog offers
 * it and what it sends. The form itself is replaced by one that hands out its
 * props.
 */

const mocks = vi.hoisted(() => ({
  form: undefined as unknown,
  create: vi.fn(),
  update: vi.fn(),
  cycle: vi.fn(),
  removeCycle: vi.fn(),
  modules: vi.fn(),
  values: vi.fn(),
  setToast: vi.fn(),
  source: { id: "source", sub_issues_count: 3 } as { id: string; sub_issues_count: number } | undefined,
}));

vi.mock("./draft-issue-layout", () => ({
  DraftIssueLayout: (props: unknown) => {
    mocks.form = props;
    return null;
  },
}));
vi.mock("./form", () => ({ IssueFormRoot: () => null }));
vi.mock("@makeplane/propel/components/dialog", () => ({
  Dialog: ({ children }: { children: React.ReactNode }) => children,
  DialogContent: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) => (values ? `${key} ${JSON.stringify(values)}` : key),
  }),
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: mocks.setToast }));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme", projectId: "project" }) }));
vi.mock("@/hooks/context/use-issue-modal", () => ({
  useIssueModal: () => ({
    allowedProjectIds: ["project", "other"],
    getPropertyValuesBundle: () => Promise.resolve({ size: ["L"] }),
    handleCreateSubWorkItem: () => Promise.resolve(),
    handleCreateUpdatePropertyValues: mocks.values,
    setIssuePropertyValues: () => {},
  }),
}));
vi.mock("@/hooks/store/use-cycle", () => ({ useCycle: () => ({ fetchCycleDetails: () => Promise.resolve() }) }));
vi.mock("@/hooks/store/use-editor-asset", () => ({ useEditorAsset: () => ({}) }));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({ fetchIssue: () => Promise.resolve({}), issue: { getIssueById: () => mocks.source } }),
}));
vi.mock("@/hooks/store/use-issues", () => ({
  useIssues: () => ({
    issues: {
      createIssue: mocks.create,
      addIssueToCycle: mocks.cycle,
      removeIssueFromCycle: mocks.removeCycle,
      changeModulesInIssue: mocks.modules,
    },
  }),
}));
vi.mock("@/hooks/store/use-module", () => ({ useModule: () => ({}) }));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ getProjectByIdentifier: () => undefined }) }));
vi.mock("@/hooks/use-issue-layout-store", () => ({ useIssueStoreType: () => "PROJECT" }));
vi.mock("@/hooks/use-issues-actions", () => ({
  useIssuesActions: () => ({ createIssue: mocks.create, updateIssue: mocks.update }),
}));
vi.mock("@/helpers/pending-editor-asset", () => ({
  bindPendingEditorAssets: () => Promise.resolve(),
  pendingAssetIdsInProject: () => [],
  relocatePendingEditorAssets: vi.fn(),
}));
vi.mock("@/services/file.service", () => ({ FileService: vi.fn() }));
vi.mock("../create-issue-toast-action-items", () => ({ useCreateIssueToastActions: () => () => undefined }));

const form = () => mocks.form as IssueFormProps;

const openCopy = async (
  data: Partial<TIssue> = { project_id: "project", sourceIssueId: "source" },
  onClose: () => void = () => {}
) => {
  await act(async () => {
    render(<CreateUpdateIssueModalBase isOpen onClose={onClose} data={data} />);
  });
};

const save = (payload: Partial<TIssue> = {}) =>
  act(async () => {
    await form()
      .onSubmit({ name: "Copy", project_id: "project", ...payload })
      .catch(() => {});
  });

const sent = (call = 0) => mocks.create.mock.calls[call][1];

beforeEach(() => {
  mocks.source = { id: "source", sub_issues_count: 3 };
  mocks.create.mockResolvedValue({ id: "new", project_id: "project" });
  for (const mock of [mocks.update, mocks.cycle, mocks.modules, mocks.values])
    mock.mockReset().mockResolvedValue(undefined);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Make a copy of a work item with sub-work items", () => {
  it("offers them, switched on, and sends the source with the custom properties", async () => {
    await openCopy();
    expect(form().copySubItems).toMatchObject({ projectId: "project", count: 3, isEnabled: true });
    await save();
    expect(sent()).toMatchObject({ name: "Copy", copy_sub_items_from: "source", property_values: { size: ["L"] } });
  });

  it("sends nothing about them when switched off", async () => {
    await openCopy();
    act(() => form().copySubItems?.onChange(false));
    expect(form().copySubItems?.isEnabled).toBe(false);
    await save();
    expect(sent()).not.toHaveProperty("copy_sub_items_from");
  });

  it("still sends the source, and keeps the choice, on a second try after a failed save", async () => {
    mocks.create.mockRejectedValueOnce({ error: "No" });
    await openCopy();
    await save();
    expect(mocks.setToast).toHaveBeenCalledWith(expect.objectContaining({ type: "error", message: "No" }));
    expect(form().copySubItems).toMatchObject({ count: 3, isEnabled: true });
    await save();
    expect(sent(1)).toMatchObject({ copy_sub_items_from: "source" });
  });

  it("leaves the next work item of Create more without them", async () => {
    await openCopy();
    act(() => form().onCreateMoreToggleChange(true));
    await save();
    expect(sent()).toMatchObject({ copy_sub_items_from: "source" });
    expect(form().copySubItems).toBeUndefined();
    await save({ name: "Unrelated" });
    expect(sent(1)).not.toHaveProperty("copy_sub_items_from");
  });

  it("says how long to wait over the hourly limit, and keeps the dialog as it was", async () => {
    mocks.create.mockRejectedValueOnce(new UploadRateLimitError("1741", { error_message: "RATE_LIMIT_EXCEEDED" }));
    const onClose = vi.fn();
    await openCopy(undefined, onClose);
    await expect(form().onSubmit({ name: "Copy", project_id: "project" })).rejects.toBeInstanceOf(UploadRateLimitError);
    expect(mocks.setToast).toHaveBeenCalledWith(
      expect.objectContaining({ type: "error", message: 'work_item_copy.sub_items.rate_limited {"minutes":30}' })
    );
    expect(onClose).not.toHaveBeenCalled();
    expect(form().copySubItems).toMatchObject({ count: 3, isEnabled: true });
    await save();
    expect(sent(1)).toMatchObject({ copy_sub_items_from: "source" });
  });

  it("offers nothing without sub-work items, and nothing for a new work item", async () => {
    mocks.source = { id: "source", sub_issues_count: 0 };
    await openCopy();
    expect(form().copySubItems).toBeUndefined();
    await save();
    expect(sent()).not.toHaveProperty("copy_sub_items_from");
    cleanup();
    mocks.source = { id: "source", sub_issues_count: 3 };
    await openCopy({ project_id: "project" });
    expect(form().copySubItems).toBeUndefined();
  });

  it("does not send them into another project, nor more than the limit", async () => {
    await openCopy();
    await save({ project_id: "other" });
    expect(sent()).not.toHaveProperty("copy_sub_items_from");
    mocks.source = { id: "source", sub_issues_count: 101 };
    cleanup();
    await openCopy();
    await save();
    expect(sent(1)).not.toHaveProperty("copy_sub_items_from");
  });

  it("does not depend on the type chosen in the form", async () => {
    await openCopy();
    await save({ type_id: "another" });
    expect(sent()).toMatchObject({ type_id: "another", copy_sub_items_from: "source" });
  });

  it("says how many assignments were left out", async () => {
    mocks.create.mockResolvedValue({ id: "new", project_id: "project", skipped_assignees: 2 });
    await openCopy();
    await save();
    expect(mocks.setToast).toHaveBeenLastCalledWith(
      expect.objectContaining({ type: "warning", message: expect.stringContaining('"count":2') })
    );
  });
});

describe("Creating a Workshop", () => {
  it("says how many tasks the checklist added and who was left out", async () => {
    mocks.create.mockResolvedValue({
      id: "new",
      project_id: "project",
      checklist: { created: 12, skipped_assignees: ["Anna"], failed: false, due_today: 5 },
    });
    await openCopy({ project_id: "project" });
    await save({ checklist_template_id: "online" } as Partial<TIssue>);
    expect(sent()).toMatchObject({ checklist_template_id: "online" });
    expect(mocks.setToast.mock.calls.map(([toast]) => [toast.type, toast.message])).toEqual([
      ["success", 'workshop_checklist.created {"count":12} workshop_planner.checklist_dates.due_today {"count":5}'],
      ["warning", 'workshop_checklist.skipped {"names":"Anna"}'],
    ]);
  });

  it("says so when the checklist could not be added", async () => {
    mocks.create.mockResolvedValue({
      id: "new",
      project_id: "project",
      checklist: { created: 0, skipped_assignees: [], failed: true, due_today: 0 },
    });
    await openCopy({ project_id: "project" });
    await save();
    expect(mocks.setToast).toHaveBeenLastCalledWith(
      expect.objectContaining({ type: "warning", message: 'workshop_checklist.failed {"count":1}' })
    );
  });

  it.each([
    [{ assignees: "A Workshop needs a trainer." }, "workshop_checklist.trainer_required"],
    [{ checklist_template_id: ["Gone"] }, "workshop_checklist.gone"],
  ])("explains the refusal %j", async (error, message) => {
    mocks.create.mockRejectedValueOnce(error);
    await openCopy({ project_id: "project" });
    await save();
    expect(mocks.setToast).toHaveBeenCalledWith(
      expect.objectContaining({ type: "error", message: expect.stringContaining(message) })
    );
  });
});

describe("Turning a work item into a Workshop", () => {
  it("passes a refusal on to the form, which keeps what was entered, and names the field to fill in", async () => {
    const refusal = { assignees: ["A Workshop needs a trainer."] };
    mocks.update.mockRejectedValueOnce(refusal);
    const onClose = vi.fn();
    await openCopy({ id: "task", project_id: "project", type_id: "task" }, onClose);
    // Editing one assigns nobody named only as a trainer, so the message names the assignees alone.
    await expect(form().onSubmit({ project_id: "project", type_id: "workshop" })).rejects.toBe(refusal);
    expect(mocks.setToast.mock.calls.map(([toast]) => [toast.type, toast.message])).toEqual([
      ["error", 'workshop_checklist.assignee_required {"assignees":"assignees"}'],
    ]);
    expect(onClose).not.toHaveBeenCalled();
  });

  const edit = {
    project_id: "project",
    type_id: "workshop",
    start_date: "2027-05-01",
    cycle_id: "cycle",
    module_ids: ["module"],
  } as Partial<TIssue>;
  const calls = () => [mocks.update, mocks.cycle, mocks.modules, mocks.values].map((mock) => mock.mock.calls.length);
  const openTask = async (onClose: () => void) => {
    await openCopy(
      { id: "task", project_id: "project", type_id: "task", start_date: null, cycle_id: null, module_ids: [] },
      onClose
    );
    expect(form().data?.type_id).toBe("task");
  };

  it.each([
    ["cycle", "common.cycle", [1, 2, 1, 1]],
    ["modules", "common.modules", [1, 1, 2, 1]],
    ["values", "common.custom_properties", [1, 1, 1, 2]],
  ] as const)("repeats only what failed after the work item itself was saved: %s", async (step, part, expected) => {
    mocks[step].mockRejectedValueOnce({ error: "Reason" });
    const onClose = vi.fn();
    await openTask(onClose);
    await save({ ...edit, checklist_template_id: "online" } as Partial<TIssue>);
    expect(mocks.setToast.mock.calls.map(([toast]) => [toast.type, toast.message])).toEqual([
      ["error", `issue_partly_updated {"part":"${part}"} Reason`],
    ]);
    expect(onClose).not.toHaveBeenCalled();
    // The form reads from the type that there is no checklist to choose any more.
    expect(form().data?.type_id).toBe("workshop");
    await save(edit);
    expect(calls()).toEqual(expected);
    expect(mocks.setToast).toHaveBeenLastCalledWith(expect.objectContaining({ type: "success" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("saves the work item again when something else changed before the retry", async () => {
    mocks.modules.mockRejectedValueOnce(undefined);
    await openTask(() => {});
    await save(edit);
    expect(mocks.setToast).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'issue_partly_updated {"part":"common.modules"}' })
    );
    // The start date and the cycle are back as they were, which the form does not count as a change.
    const { start_date: _date, cycle_id: _cycle, ...rest } = edit;
    await save({ ...rest, priority: "high" });
    expect(mocks.update).toHaveBeenLastCalledWith(
      "project",
      "task",
      expect.objectContaining({ start_date: null, priority: "high" })
    );
    expect(mocks.removeCycle).toHaveBeenCalledWith("acme", "project", "cycle", "task");
    expect(calls()).toEqual([2, 1, 2, 1]);
  });

  it("starts afresh when it is opened again", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    const data = { id: "task", project_id: "project", type_id: "task" };
    const modal = (isOpen: boolean) => <CreateUpdateIssueModalBase isOpen={isOpen} onClose={() => {}} data={data} />;
    const { rerender } = render(modal(true));
    await act(async () => {});
    await save(edit);
    expect(form().data?.type_id).toBe("workshop");
    await act(async () => rerender(modal(false)));
    await act(async () => rerender(modal(true)));
    expect(form().data?.type_id).toBe("task");
  });
});

describe("IssueCopySubItems", () => {
  it("names the count and reports the change", () => {
    const onChange = vi.fn();
    render(<IssueCopySubItems count={3} isEnabled onChange={onChange} />);
    const control = screen.getByRole("switch", { name: /"count":3/ });
    expect(control.getAttribute("aria-checked")).toBe("true");
    fireEvent.click(control);
    expect(onChange).toHaveBeenCalledWith(false);
  });

  it("is off and disabled above the limit, with the reason", () => {
    render(<IssueCopySubItems count={101} isEnabled onChange={() => {}} />);
    const control = screen.getByRole("switch");
    expect(control.getAttribute("aria-checked")).toBe("false");
    expect(control.getAttribute("aria-disabled") ?? control.getAttribute("disabled")).not.toBeNull();
    screen.getByText(/too_many {"max":100}/);
  });
});
