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
import { rootStore } from "@/lib/store-context";
import { IssueService } from "@/services/issue/issue.service";
import type { IssueSubIssuesStore } from "@/store/issue/issue-details/sub_issues.store";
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
  projectCreate: vi.fn(),
  draftUpdate: vi.fn(),
  bindAssets: vi.fn(),
  cycleDetails: vi.fn(),
  moduleDetails: vi.fn(),
  propertyValues: {} as Record<string, string[]>,
  params: { workspaceSlug: "acme", projectId: "project" } as Record<string, string>,
  fetchIssue: vi.fn(),
  setToast: vi.fn(),
  dismissToast: vi.fn(),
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
vi.mock("@plane/blocks/toast", () => ({ setToast: mocks.setToast, dismissToast: mocks.dismissToast }));
vi.mock("next/navigation", () => ({ useParams: () => mocks.params }));
vi.mock("@/hooks/context/use-issue-modal", () => ({
  useIssueModal: () => ({
    allowedProjectIds: ["project", "other"],
    getPropertyValuesBundle: () => Promise.resolve({ size: ["L"] }),
    handleCreateSubWorkItem: () => Promise.resolve(),
    handleCreateUpdatePropertyValues: mocks.values,
    issuePropertyValues: mocks.propertyValues,
    setIssuePropertyValues: () => {},
  }),
}));
vi.mock("@/hooks/store/use-cycle", () => ({ useCycle: () => ({ fetchCycleDetails: mocks.cycleDetails }) }));
vi.mock("@/hooks/store/use-editor-asset", () => ({ useEditorAsset: () => ({}) }));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({ fetchIssue: mocks.fetchIssue, issue: { getIssueById: () => mocks.source } }),
}));
vi.mock("@/hooks/store/use-issues", () => ({
  useIssues: () => ({
    issues: {
      createIssue: mocks.projectCreate,
      updateIssue: mocks.draftUpdate,
      addIssueToCycle: mocks.cycle,
      removeIssueFromCycle: mocks.removeCycle,
      changeModulesInIssue: mocks.modules,
    },
  }),
}));
vi.mock("@/hooks/store/use-module", () => ({ useModule: () => ({ fetchModuleDetails: mocks.moduleDetails }) }));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ getProjectByIdentifier: () => undefined }) }));
vi.mock("@/hooks/use-issue-layout-store", () => ({ useIssueStoreType: () => "PROJECT" }));
vi.mock("@/hooks/use-issues-actions", () => ({
  useIssuesActions: () => ({ createIssue: mocks.create, updateIssue: mocks.update }),
}));
vi.mock("@/helpers/pending-editor-asset", () => ({
  bindPendingEditorAssets: mocks.bindAssets,
  pendingAssetIdsInProject: (assets: { assetId: string }[]) => assets.map(({ assetId }) => assetId),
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
  mocks.fetchIssue.mockResolvedValue({});
  mocks.propertyValues = {};
  mocks.params = { workspaceSlug: "acme", projectId: "project" };
  for (const mock of [
    mocks.cycleDetails,
    mocks.moduleDetails,
    mocks.projectCreate,
    mocks.bindAssets,
    mocks.update,
    mocks.cycle,
    mocks.modules,
    mocks.values,
  ])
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

  // The row of a list has no description; the dialog loads it from the source.
  it.each(["create", "modules"] as const)("keeps the description it loaded when a save fails: %s", async (step) => {
    mocks[step].mockRejectedValueOnce({ error: "Reason" });
    mocks.fetchIssue.mockResolvedValue({ description_html: "<p>Source</p>" });
    await openCopy();
    mocks.fetchIssue.mockClear();
    await save({ module_ids: ["module"] });
    expect(mocks.setToast).toHaveBeenLastCalledWith(expect.objectContaining({ type: "error" }));
    // Loading it again would put it over what was typed.
    act(() => form().onCreateMoreToggleChange(true));
    expect(mocks.fetchIssue).not.toHaveBeenCalled();
    expect(form().data?.description_html).toBe("<p>Source</p>");
    await save({ module_ids: ["module"] });
    expect(mocks.setToast).toHaveBeenLastCalledWith(expect.objectContaining({ type: "success" }));
    expect(mocks.create).toHaveBeenCalledTimes(step === "create" ? 2 : 1);
  });

  it.each([undefined, "<p>Source</p>"])("starts the next work item of Create more afresh: %s", async (description) => {
    mocks.fetchIssue.mockResolvedValue({ description_html: "<p>Source</p>" });
    await openCopy({ project_id: "project", sourceIssueId: "source", description_html: description });
    act(() => form().onCreateMoreToggleChange(true));
    expect(form().data).toMatchObject({ sourceIssueId: "source", description_html: "<p>Source</p>" });
    await save();
    // The form lets the project be chosen again.
    expect(form().data?.sourceIssueId).toBeUndefined();
    expect(form().data?.description_html).toBe("<p></p>");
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
    mocks.setToast.mockReturnValueOnce("failed");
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
    expect(mocks.dismissToast.mock.calls).toEqual([["failed"]]);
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

  it("measures a third attempt against what the dialog was opened with", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" }).mockRejectedValueOnce({ error: "Reason" });
    const data = { id: "task", project_id: "project", type_id: "task", start_date: null, module_ids: [] };
    const { rerender } = render(<CreateUpdateIssueModalBase isOpen onClose={() => {}} data={data} />);
    await act(async () => {});
    await save(edit);
    // The list hands over the row as the first attempt saved it.
    const row = { ...data, type_id: "workshop", start_date: "2027-05-01" };
    await act(async () => rerender(<CreateUpdateIssueModalBase isOpen onClose={() => {}} data={row} />));
    await save(edit);
    const { start_date: _date, ...rest } = edit;
    await save(rest);
    expect(mocks.update).toHaveBeenLastCalledWith("project", "task", expect.objectContaining({ start_date: null }));
  });

  it("knows nothing as saved when the work item itself was refused", async () => {
    mocks.update.mockRejectedValueOnce({ error: "Reason" });
    await openTask(() => {});
    await save(edit);
    expect(mocks.setToast).toHaveBeenLastCalledWith(expect.objectContaining({ message: "Reason" }));
    expect(form().data?.type_id).toBe("task");
    await save(edit);
    expect(calls()).toEqual([2, 1, 1, 1]);
  });

  it("does not repeat what is done before the first save", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    const before = vi.fn().mockResolvedValue(undefined);
    await act(async () => {
      render(
        <CreateUpdateIssueModalBase
          isOpen
          onClose={() => {}}
          beforeFormSubmit={before}
          data={{ id: "task", project_id: "project", type_id: "task" }}
        />
      );
    });
    await save(edit);
    await save(edit);
    expect(before).toHaveBeenCalledTimes(1);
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

describe("Editing the cycle and the modules of a work item", () => {
  const data = { id: "task", project_id: "project", type_id: "task", cycle_id: null, module_ids: [] };
  const wanted = { priority: "high", cycle_id: "cycle", module_ids: ["module"] } as Partial<TIssue>;
  const openEdit = (props: object = {}) =>
    act(async () => {
      render(<CreateUpdateIssueModalBase isOpen onClose={() => {}} data={data} {...props} />);
    });

  // The store shows at once what an update names, and the update does not save these two.
  it.each([undefined, "cycle", "modules"] as const)("leaves both to their own requests, failing: %s", async (step) => {
    if (step) mocks[step].mockRejectedValueOnce({ error: "Reason" });
    await openEdit();
    await save(wanted);
    expect(mocks.update).toHaveBeenCalledTimes(1);
    expect(mocks.update.mock.calls[0][2]).toMatchObject({ priority: "high" });
    expect(mocks.update.mock.calls[0][2]).not.toHaveProperty("cycle_id");
    expect(mocks.update.mock.calls[0][2]).not.toHaveProperty("module_ids");
    expect(mocks.cycle).toHaveBeenCalledWith("acme", "project", "cycle", ["task"], false);
    expect(mocks.modules).toHaveBeenCalledTimes(step === "cycle" ? 0 : 1);
  });

  it("keeps them in the update of a draft, which saves them itself", async () => {
    await openEdit({ isDraft: true });
    await save(wanted);
    expect(mocks.draftUpdate).toHaveBeenCalledWith("acme", "task", expect.objectContaining(wanted));
  });
});

describe("Creating a work item whose cycle or modules could not be saved", () => {
  const item = { project_id: "project", type_id: "task", cycle_id: "cycle", module_ids: ["module"] } as Partial<TIssue>;
  const onSubmit = vi.fn();
  const onClose = vi.fn();
  const openNew = (props: object = {}) =>
    act(async () => {
      render(
        <CreateUpdateIssueModalBase
          isOpen
          onClose={onClose}
          onSubmit={onSubmit}
          data={{ project_id: "project" }}
          {...props}
        />
      );
    });
  const calls = () =>
    [mocks.create, mocks.update, mocks.cycle, mocks.modules, mocks.values].map((mock) => mock.mock.calls.length);
  const toasts = () => mocks.setToast.mock.calls.map(([toast]) => [toast.type, toast.message]);

  it.each([
    ["cycle", "common.cycle", [1, 0, 2, 1, 0]],
    ["modules", "common.modules", [1, 0, 1, 2, 0]],
  ] as const)("creates it once and repeats only what failed: %s", async (step, part, expected) => {
    mocks[step].mockRejectedValueOnce({ error: "Reason" });
    await openNew();
    await save(item);
    expect(toasts()).toEqual([["error", `issue_partly_updated {"part":"${part}"} Reason`]]);
    expect(form().created).toMatchObject({ id: "new", type_id: "task" });
    // It cannot be created in another project any more.
    expect(form().isProjectSelectionDisabled).toBe(true);
    expect(onSubmit).not.toHaveBeenCalled();
    await save(item);
    expect(calls()).toEqual(expected);
    expect(toasts().at(-1)).toEqual(["success", "issue_created_successfully"]);
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ id: "new", project_id: "project" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("sends a second change alone, without what the server filled in itself", async () => {
    mocks.cycle.mockRejectedValueOnce({ error: "Reason" });
    await openNew();
    // Naming a trainer assigned them; the form still holds no assignee.
    await save({ ...item, assignee_ids: [], priority: "none" });
    await save({ ...item, assignee_ids: [], priority: "high" });
    expect(mocks.update).toHaveBeenCalledTimes(1);
    expect(mocks.update).toHaveBeenCalledWith("project", "new", { priority: "high" });
    expect(mocks.create).toHaveBeenCalledTimes(1);
  });

  it("saves custom properties again only when they changed", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    mocks.propertyValues = { size: ["L"] };
    await openNew();
    await save(item);
    mocks.propertyValues = { size: ["M"] };
    act(() => form().onChange?.({ name: "Copy" }));
    await save(item);
    expect(mocks.values).toHaveBeenCalledWith(expect.objectContaining({ issueId: "new", issueTypeId: "task" }));
    expect(mocks.create).toHaveBeenCalledTimes(1);
  });

  it("goes on to a new one with Create more", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    await openNew();
    act(() => form().onCreateMoreToggleChange(true));
    await save(item);
    await save(item);
    expect(onClose).not.toHaveBeenCalled();
    expect(form().created).toBeUndefined();
    expect(form().isProjectSelectionDisabled).toBe(false);
    mocks.create.mockResolvedValue({ id: "next", project_id: "project" });
    await save({ ...item, module_ids: null });
    expect(mocks.create).toHaveBeenCalledTimes(2);
    expect(mocks.cycle).toHaveBeenLastCalledWith("acme", "project", "cycle", ["next"], false);
  });

  describe("with people left out", () => {
    const LEFT_OUT = [
      ["warning", 'work_item_copy.sub_items.skipped_assignees {"count":2}'],
      ["warning", 'workshop_checklist.skipped {"names":"Anna"}'],
    ];
    const ERROR = ["error", 'issue_partly_updated {"part":"common.modules"} Reason'];

    beforeEach(() => {
      mocks.modules.mockRejectedValueOnce({ error: "Reason" });
      mocks.create.mockResolvedValue({
        id: "new",
        project_id: "project",
        skipped_assignees: 2,
        checklist: { created: 3, skipped_assignees: ["Anna"], failed: false, due_today: 0 },
      });
    });

    it("copies the sub-work items once, and names the people once, when everything is saved", async () => {
      mocks.modules.mockRejectedValueOnce({ error: "Reason" });
      await openNew({ data: { project_id: "project", sourceIssueId: "source" } });
      await save(item);
      expect(sent()).toMatchObject({ copy_sub_items_from: "source" });
      expect(form().copySubItems).toBeUndefined();
      // Nothing may cover the message about the part that was not saved.
      expect(toasts()).toEqual([ERROR]);
      await save(item);
      expect(toasts()).toEqual([ERROR, ERROR]);
      await save(item);
      expect(mocks.create).toHaveBeenCalledTimes(1);
      expect(toasts().slice(2)).toEqual([["success", 'workshop_checklist.created {"count":3}'], ...LEFT_OUT]);
    });

    it("names the people when it is closed without the rest", async () => {
      await openNew();
      await save(item);
      expect(toasts()).toEqual([ERROR]);
      act(() => form().onClose());
      expect(toasts()).toEqual([ERROR, ...LEFT_OUT]);
    });
  });

  describe("closed during a save", () => {
    /** Starts a save whose request for the modules waits for `finish`. */
    const saveSlowly = async (payload: Partial<TIssue> = {}) => {
      let resolve!: () => void;
      let reject!: (error: unknown) => void;
      mocks.modules.mockReturnValueOnce(
        new Promise<void>((yes, no) => {
          resolve = yes;
          reject = no;
        })
      );
      const props = form();
      let saving: Promise<unknown> | undefined;
      await act(async () => {
        saving = props.onSubmit({ name: "Copy", project_id: "project", ...item, ...payload }).catch(() => {});
      });
      return {
        close: () => act(async () => props.onClose()),
        finish: (error?: unknown) =>
          act(async () => {
            if (error) reject(error);
            else resolve();
            await saving;
          }),
      };
    };
    const created = {
      id: "new",
      project_id: "project",
      skipped_assignees: 2,
      checklist: { created: 3, skipped_assignees: ["Anna"], failed: false, due_today: 0 },
    };

    beforeEach(() => {
      mocks.create.mockResolvedValue(created);
    });

    it.each(["close first", "answer first"])("reports the work item and the people once: %s", async (order) => {
      mocks.modules.mockRejectedValueOnce({ error: "Reason" });
      await openNew();
      await save(item);
      const { close, finish } = await saveSlowly({ name: "Renamed" });
      if (order === "answer first") await finish();
      await close();
      // Whoever opened the dialog may load the work item now, so it has to be complete.
      expect(onSubmit).toHaveBeenCalledTimes(order === "answer first" ? 1 : 0);
      if (order === "close first") await finish();
      expect(onSubmit.mock.calls).toEqual([[expect.objectContaining({ id: "new", name: "Renamed" })]]);
      expect(toasts().filter(([type]) => type === "warning")).toHaveLength(2);
      if (order === "close first") expect(onClose).toHaveBeenCalledTimes(1);
    });

    it.each(["first save", "retry"])("reports it once when the %s fails after that", async (attempt) => {
      await openNew();
      if (attempt === "retry") {
        mocks.modules.mockRejectedValueOnce({ error: "Reason" });
        await save(item);
      }
      const { close, finish } = await saveSlowly();
      await close();
      expect(onSubmit).not.toHaveBeenCalled();
      await finish({ error: "Reason" });
      expect(onSubmit.mock.calls).toEqual([[expect.objectContaining({ id: "new" })]]);
      expect(onClose).toHaveBeenCalledTimes(1);
    });

    it.each(["first save", "retry"])("names the people once when the %s fails after that", async (attempt) => {
      await openNew({ data: { project_id: "project", sourceIssueId: "source" } });
      if (attempt === "retry") {
        mocks.modules.mockRejectedValueOnce({ error: "Reason" });
        await save(item);
      }
      const { close, finish } = await saveSlowly();
      mocks.setToast.mockClear();
      await close();
      await finish({ error: "Reason" });
      // The error is the newest one, so it lies in front.
      expect(toasts()).toEqual([
        ["warning", 'work_item_copy.sub_items.skipped_assignees {"count":2}'],
        ["warning", 'workshop_checklist.skipped {"names":"Anna"}'],
        ["error", 'issue_partly_updated {"part":"common.modules"} Reason'],
      ]);
    });

    it("reports each work item of Create more once", async () => {
      await openNew();
      act(() => form().onCreateMoreToggleChange(true));
      await save(item);
      mocks.create.mockResolvedValue({ ...created, id: "next" });
      mocks.modules.mockRejectedValueOnce({ error: "Reason" });
      await save(item);
      const { close, finish } = await saveSlowly();
      await close();
      await finish();
      expect(onSubmit.mock.calls.map(([{ id }]) => id)).toEqual(["new", "next"]);
      expect(onClose).toHaveBeenCalledTimes(1);
    });

    it("adds a new sub-work item to its parent once", async () => {
      const { issueDetail, issues } = rootStore.issue;
      const store = issueDetail.subIssues as IssueSubIssuesStore;
      vi.spyOn(store.issueService, "addSubIssues").mockResolvedValue({
        sub_issues: [created],
        state_distribution: { backlog: ["new"] },
      } as never);
      mocks.modules.mockRejectedValueOnce({ error: "Reason" });
      await openNew({
        onSubmit: ({ id }: TIssue) => store.createSubIssues("acme", "project", "parent", [id]),
      });
      await save(item);
      const { close, finish } = await saveSlowly();
      await close();
      await finish();
      expect(store.subIssuesByIssueId("parent")).toEqual(["new"]);
      expect(issues.issuesMap.parent.sub_issues_count).toBe(1);
    });
  });

  it("takes the message of a failed save away with the next one", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    mocks.setToast.mockReturnValueOnce("first");
    await openNew();
    await save(item);
    expect(mocks.dismissToast).not.toHaveBeenCalled();
    await save(item);
    expect(mocks.dismissToast.mock.calls).toEqual([["first"]]);
  });

  it("tells whoever opened it about the work item when it is closed without the rest", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    await openNew();
    await save(item);
    act(() => form().onClose());
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ id: "new" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("attaches an image added before the retry", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    await openNew();
    act(() => form().onAssetUpload("first"));
    await save(item);
    act(() => form().onAssetUpload("second"));
    await save(item);
    expect(mocks.bindAssets.mock.calls.map(([{ entityId, assetIds }]) => [entityId, assetIds])).toEqual([
      ["new", ["first"]],
      ["new", ["second"]],
    ]);
  });

  it.each([
    ["CYCLE", { cycleId: "cycle" }, "cycle"],
    ["MODULE", { moduleId: "module" }, "modules"],
  ] as const)("creates it once on the page of a %s too", async (storeType, params, step) => {
    mocks.params = { ...mocks.params, ...params };
    mocks.projectCreate.mockResolvedValue({ id: "new", project_id: "project" });
    mocks[step].mockRejectedValueOnce({ error: "Reason" });
    await openNew({ storeType });
    await save(item);
    await save(item);
    // The page's own store creates and adds in one call, which cannot say what failed.
    expect(calls()).toEqual([0, 0, step === "cycle" ? 2 : 1, step === "modules" ? 2 : 1, 0]);
    expect(mocks.projectCreate).toHaveBeenCalledTimes(1);
    // The page's store refreshes its own cycle or module.
    expect(mocks.cycleDetails).toHaveBeenCalledTimes(storeType === "CYCLE" ? 0 : 1);
    expect(mocks.moduleDetails).toHaveBeenCalledTimes(storeType === "MODULE" ? 0 : 1);
  });

  it("adds it to the cycle without loading it again, which could fail after the cycle was saved", async () => {
    mocks.cycleDetails.mockRejectedValue(new Error("offline"));
    await openNew();
    await save(item);
    expect(mocks.cycle).toHaveBeenCalledWith("acme", "project", "cycle", ["new"], false);
    expect(toasts()).toEqual([["success", "issue_created_successfully"]]);
  });

  it("attaches an image on the retry when that failed the first time, and never to the next one", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    mocks.bindAssets.mockRejectedValueOnce(new Error("offline"));
    await openNew();
    act(() => form().onCreateMoreToggleChange(true));
    act(() => form().onAssetUpload("image"));
    await save(item);
    await save(item);
    expect(mocks.bindAssets.mock.calls.map(([{ assetIds }]) => assetIds)).toEqual([["image"], ["image"]]);

    act(() => form().onAssetUpload("lost"));
    mocks.bindAssets.mockRejectedValueOnce(new Error("offline"));
    await save(item);
    await save(item);
    expect(mocks.bindAssets.mock.calls.slice(2).map(([{ assetIds }]) => assetIds)).toEqual([["lost"], []]);
  });

  it("sends the checklist chosen for a task that became a Workshop before the retry", async () => {
    mocks.modules.mockRejectedValueOnce({ error: "Reason" });
    await openNew();
    await save(item);
    await save({ ...item, type_id: "workshop", checklist_template_id: "online" } as Partial<TIssue>);
    expect(mocks.update).toHaveBeenCalledWith("project", "new", {
      type_id: "workshop",
      checklist_template_id: "online",
    });
  });

  it("creates again when the work item itself was refused", async () => {
    mocks.create.mockRejectedValueOnce({ error: "Reason" });
    await openNew();
    await save(item);
    expect(toasts()).toEqual([["error", "Reason"]]);
    expect(form().created).toBeUndefined();
    await save(item);
    expect(calls()).toEqual([2, 0, 1, 1, 0]);
  });

  describe("whose answer was lost", () => {
    // What the server says to a key it has seen, after what a proxy says or the lost connection.
    const existing = { id: "new", project_id: "project", type_id: "task", cycle_id: null, module_ids: [] };
    const lose = (answer: object = {}) => {
      mocks.create.mockRejectedValueOnce(undefined);
      mocks.create.mockResolvedValueOnce({ ...existing, ...answer, already_created: true });
    };
    const key = (call: number) => sent(call).idempotency_key;

    it("sends the same key again and then the cycle and the modules, once", async () => {
      lose();
      await openNew();
      await save({ ...item, assignee_ids: [], checklist_template_id: "online" } as Partial<TIssue>);
      expect(toasts()).toEqual([["error", "issue_creation_failed"]]);
      expect(form().created).toBeUndefined();
      await save({ ...item, assignee_ids: [], checklist_template_id: "online" } as Partial<TIssue>);
      expect(key(0)).toMatch(/^[0-9a-f-]{36}$/);
      expect(key(1)).toBe(key(0));
      expect(calls()).toEqual([2, 0, 1, 1, 0]);
      expect(toasts().slice(1)).toEqual([["success", "issue_created_successfully"]]);
      expect(onSubmit).toHaveBeenCalledTimes(1);
      expect(onSubmit).toHaveBeenCalledWith(existing);
      expect(onClose).toHaveBeenCalledTimes(1);
    });

    it("saves what was edited in between, and nothing else", async () => {
      lose();
      mocks.propertyValues = { size: ["L"] };
      await openNew();
      await save({ ...item, priority: "none", assignee_ids: [] });
      mocks.propertyValues = { size: ["M"] };
      act(() => form().onChange?.({ name: "Copy" }));
      await save({ ...item, priority: "high", assignee_ids: [] });
      expect(mocks.update.mock.calls).toEqual([["project", "new", { priority: "high" }]]);
      expect(calls()).toEqual([2, 1, 1, 1, 1]);
    });

    it("saves an edit taken back, because any of the attempts may have created it", async () => {
      mocks.create.mockRejectedValueOnce(undefined);
      lose();
      await openNew();
      await save({ ...item, priority: "none" });
      await save({ ...item, priority: "high" });
      await save({ ...item, priority: "none" });
      expect(new Set([key(0), key(1), key(2)]).size).toBe(1);
      expect(mocks.update.mock.calls).toEqual([["project", "new", { priority: "none" }]]);
    });

    it("sends the chosen checklist only when the work item becomes a Workshop now", async () => {
      lose();
      await openNew();
      await save(item);
      const workshop = { ...item, type_id: "workshop", checklist_template_id: "online" } as Partial<TIssue>;
      await save(workshop);
      expect(mocks.update.mock.calls[0][2]).toEqual({ type_id: "workshop", checklist_template_id: "online" });
      expect(toasts().at(-1)?.[0]).toBe("success");
    });

    it("says that another checklist chosen in between has no effect", async () => {
      lose({ type_id: "workshop" });
      await openNew();
      await save({ ...item, type_id: "workshop", checklist_template_id: "online" } as Partial<TIssue>);
      await save({
        ...item,
        type_id: "workshop",
        priority: "high",
        checklist_template_id: "onsite",
      } as Partial<TIssue>);
      expect(mocks.update.mock.calls[0][2]).toEqual({ priority: "high" });
      expect(toasts().slice(1)).toEqual([
        ["success", "issue_created_successfully"],
        ["warning", "work_item_copy.already_created"],
      ]);
    });

    it("says so for sub-work items switched off in between", async () => {
      lose();
      await openCopy();
      await save();
      act(() => form().copySubItems?.onChange(false));
      await save();
      expect(toasts().at(-1)).toEqual(["warning", "work_item_copy.already_created"]);
    });

    it("says so for a checklist that stays when the type is no longer Workshop", async () => {
      lose({ type_id: "workshop" });
      await openNew();
      await save({ ...item, type_id: "workshop", checklist_template_id: "online" } as Partial<TIssue>);
      await save(item);
      expect(mocks.update.mock.calls[0][2]).toEqual({ type_id: "task" });
      expect(toasts().at(-1)).toEqual(["warning", "work_item_copy.already_created"]);
    });

    // What the dialog gets when the server, or something before it, answers like this.
    const failure = async (response: object | undefined, data: object = {}) => {
      const service = new IssueService();
      vi.spyOn(service, "post").mockRejectedValue({ response });
      return service.createIssue("acme", "project", data).catch((error: unknown) => error);
    };

    it.each([
      ["a 400 with fields", { status: 400, data: { target_date: ["Reason"] } }, {}],
      ["a 400 with a message", { status: 400, data: { error: "Reason" } }, {}],
      ["the hourly limit of copies", { status: 429, data: {}, headers: {} }, { copy_sub_items_from: "source" }],
    ])("does not count an attempt refused with %s", async (_, response, data) => {
      const workshop = { ...item, type_id: "workshop", checklist_template_id: "onsite" } as Partial<TIssue>;
      mocks.create.mockRejectedValueOnce(await failure(response, data));
      lose({ type_id: "workshop" });
      await openNew();
      await save({ ...workshop, priority: "high", checklist_template_id: "online" } as Partial<TIssue>);
      await save(workshop);
      await save(workshop);
      expect(mocks.update).not.toHaveBeenCalled();
      expect(toasts().at(-1)).toEqual(["success", "issue_created_successfully"]);
    });

    it.each([
      ["a gateway's timeout", { status: 504, data: { message: "Endpoint request timed out" } }],
      ["a server error", { status: 500, data: { error: "Something went wrong please try again later" } }],
      ["a server error without a body", { status: 500, data: {} }],
      ["a proxy's page", { status: 502, data: "<html></html>" }],
      ["a lost connection", undefined],
    ])("saves what was edited after %s", async (_, response) => {
      mocks.create.mockRejectedValueOnce(await failure(response));
      mocks.create.mockResolvedValueOnce({ ...existing, already_created: true });
      await openNew();
      await save({ ...item, priority: "none" });
      await save({ ...item, name: "Edited", priority: "high" });
      expect(mocks.update.mock.calls).toEqual([["project", "new", { name: "Edited", priority: "high" }]]);
    });

    it("does not count an attempt in another project", async () => {
      mocks.create.mockRejectedValueOnce(undefined);
      lose();
      await openNew();
      await save({ ...item, project_id: "other", priority: "high" });
      await save(item);
      await save(item);
      expect(mocks.update).not.toHaveBeenCalled();
    });

    it("says nothing about it for the next work item", async () => {
      lose({ type_id: "workshop" });
      mocks.update.mockRejectedValueOnce({ error: "Reason" });
      const workshop = { ...item, type_id: "workshop" };
      const view = render(<CreateUpdateIssueModalBase isOpen onClose={onClose} data={{ project_id: "project" }} />);
      await save({ ...workshop, checklist_template_id: "online" } as Partial<TIssue>);
      await save({ ...workshop, priority: "high", checklist_template_id: "onsite" } as Partial<TIssue>);
      act(() => form().onClose());
      expect(toasts().at(-1)).toEqual(["warning", "work_item_copy.already_created"]);
      view.rerender(<CreateUpdateIssueModalBase isOpen={false} onClose={onClose} data={{ project_id: "project" }} />);
      view.rerender(<CreateUpdateIssueModalBase isOpen onClose={onClose} data={{ project_id: "project" }} />);
      mocks.create.mockResolvedValue({ id: "next", project_id: "project" });
      await save(item);
      expect(toasts().at(-1)).toEqual(["success", "issue_created_successfully"]);
    });

    it("still says it when the dialog was closed while saving and a later step fails", async () => {
      let answer: ((response: object) => void) | undefined;
      mocks.create.mockRejectedValueOnce(undefined);
      mocks.create.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
      mocks.modules.mockRejectedValueOnce({ error: "Reason" });
      const dialog = (isOpen: boolean) => (
        <CreateUpdateIssueModalBase isOpen={isOpen} onClose={onClose} data={{ project_id: "project" }} />
      );
      const view = render(dialog(true));
      const workshop = { ...item, type_id: "workshop" };
      await save({ ...workshop, checklist_template_id: "online" } as Partial<TIssue>);
      let saving: Promise<void> | undefined;
      await act(async () => {
        saving = form()
          .onSubmit({ ...workshop, checklist_template_id: "onsite" } as Partial<TIssue>)
          .catch(() => {});
      });
      await act(async () => form().onClose());
      await act(async () => view.rerender(dialog(false)));
      await act(async () => {
        answer?.({ ...existing, type_id: "workshop", already_created: true });
        await saving;
      });
      expect(toasts().slice(-2)).toEqual([
        ["warning", "work_item_copy.already_created"],
        ["error", 'issue_partly_updated {"part":"common.modules"} Reason'],
      ]);
    });

    it("keeps the work item when the edit is refused, and creates no other", async () => {
      lose();
      mocks.update.mockRejectedValueOnce({ error: "Reason" });
      await openNew();
      await save({ ...item, priority: "none" });
      await save({ ...item, priority: "high" });
      expect(toasts().at(-1)).toEqual(["error", "Reason"]);
      expect(form().created).toMatchObject({ id: "new" });
      await save({ ...item, priority: "high" });
      expect(calls()).toEqual([2, 2, 1, 1, 0]);
      expect(onSubmit).toHaveBeenCalledTimes(1);
    });

    it("repeats only the part that failed after it", async () => {
      lose();
      mocks.modules.mockRejectedValueOnce({ error: "Reason" });
      await openNew();
      await save(item);
      await save(item);
      expect(toasts().at(-1)).toEqual(["error", 'issue_partly_updated {"part":"common.modules"} Reason']);
      await save(item);
      expect(calls()).toEqual([2, 0, 1, 2, 0]);
    });

    it("creates a new one when the work item has been deleted since", async () => {
      mocks.create.mockRejectedValueOnce(undefined);
      mocks.create.mockRejectedValueOnce({ error: "Gone", already_created: true });
      await openNew();
      await save(item);
      await save(item);
      expect(toasts().at(-1)).toEqual(["error", "Gone"]);
      await save(item);
      expect(key(1)).toBe(key(0));
      expect(key(2)).not.toBe(key(0));
    });

    it("takes a new key for the next one of Create more, and when it is opened again", async () => {
      const dialog = (isOpen: boolean) => (
        <CreateUpdateIssueModalBase isOpen={isOpen} onClose={onClose} data={{ project_id: "project" }} />
      );
      const view = render(dialog(true));
      act(() => form().onCreateMoreToggleChange(true));
      await save(item);
      mocks.create.mockRejectedValueOnce(undefined);
      await save(item);
      await act(async () => view.rerender(dialog(false)));
      await act(async () => view.rerender(dialog(true)));
      await save(item);
      expect(new Set([key(0), key(1), key(2)]).size).toBe(3);
    });

    it("sends no key with a draft", async () => {
      await openNew({ isDraft: true });
      await save(item);
      expect(mocks.projectCreate.mock.calls[0][1]).not.toHaveProperty("idempotency_key");
    });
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
