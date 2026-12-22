// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyChosenChecklist, CreateWorkshop, DEFAULT_CHECKLIST, NO_CHECKLIST } from "./create-workshop";

const state = vi.hoisted(() => ({
  types: {} as { data?: unknown; error?: unknown },
  templates: undefined as { results: unknown[] } | undefined,
  mutateTypes: vi.fn(),
  applyChecklist: vi.fn(),
  toast: vi.fn(),
  modalSubmit: null as null | ((issue: { id: string; name: string; sequence_id: number }) => Promise<void>),
  modalData: null as null | Record<string, unknown>,
}));
vi.mock("swr", () => ({
  default: (key: unknown[] | null) =>
    key?.[0] === "planner-checklist-templates"
      ? { data: state.templates }
      : { ...(key ? state.types : {}), isValidating: false, mutate: state.mutateTypes },
}));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    applyChecklist = state.applyChecklist;
    listChecklistTemplates = vi.fn();
  },
}));
vi.mock("@/plane-web/services/issue-type.service", () => ({ issueTypeService: { getIssueTypes: vi.fn() } }));
vi.mock("@/hooks/store/use-project", () => ({
  useProject: () => ({
    joinedProjectIds: ["p1"],
    getProjectById: () => ({ name: "Training", identifier: "TRN" }),
  }),
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: state.toast }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
  }),
}));
vi.mock("@/components/issues/issue-modal/modal", () => ({
  CreateUpdateIssueModal: ({
    onSubmit,
    data,
  }: {
    onSubmit: typeof state.modalSubmit;
    data: Record<string, unknown>;
  }) => {
    state.modalSubmit = onSubmit;
    state.modalData = data;
    return <p>modal</p>;
  },
}));

const templates = [
  { id: "t-default", name: "Standard", is_default: true, items: [] },
  { id: "t-other", name: "Short", is_default: false, items: [] },
];

const chooseProject = () => fireEvent.change(screen.getByLabelText("Workshop project"), { target: { value: "p1" } });

beforeEach(() => {
  state.types = { data: [{ id: "type", system_key: "workshop" }] };
  state.templates = { results: templates };
  state.mutateTypes.mockReset();
  state.applyChecklist.mockReset().mockResolvedValue({ created: [], skipped_assignees: [] });
  state.toast.mockReset();
  state.modalSubmit = null;
  state.modalData = null;
});
afterEach(cleanup);

describe("applyChosenChecklist", () => {
  it("applies the chosen template", async () => {
    await applyChosenChecklist("acme", "p1", "i1", "t-other");
    expect(state.applyChecklist).toHaveBeenCalledWith("acme", "p1", "i1", "t-other");
  });

  it("applies nothing when the coordinator chose no checklist", async () => {
    await applyChosenChecklist("acme", "p1", "i1", NO_CHECKLIST);
    expect(state.applyChecklist).not.toHaveBeenCalled();
  });

  it("leaves the choice to the server when the templates could not be listed", async () => {
    await applyChosenChecklist("acme", "p1", "i1", DEFAULT_CHECKLIST);
    expect(state.applyChecklist).toHaveBeenCalledWith("acme", "p1", "i1", undefined);
  });

  it("does not fail the creation when the template is gone", async () => {
    state.applyChecklist.mockRejectedValue({ error: "Not found." });
    await expect(applyChosenChecklist("acme", "p1", "i1", "t-other")).resolves.toBeUndefined();
  });

  it("warns when the template named people the project cannot hold", async () => {
    state.applyChecklist.mockResolvedValue({ created: [], skipped_assignees: ["u1"] });
    await applyChosenChecklist("acme", "p1", "i1", "t-other");
    expect(state.toast).toHaveBeenCalledWith(expect.objectContaining({ type: "warning" }));
  });
});

describe("create workshop", () => {
  it("preselects the default template and applies the one chosen", async () => {
    const onCreated = vi.fn();
    render(
      <CreateWorkshop
        workspaceSlug="acme"
        title="NetSec"
        trainerIds={["trainer-1"]}
        disabled={false}
        onCreated={onCreated}
      />
    );
    const select = screen.getByLabelText("workshop_planner.create.checklist") as HTMLSelectElement;
    expect(select.value).toBe(DEFAULT_CHECKLIST);
    expect([...select.options].map((option) => option.textContent)).toEqual([
      'workshop_planner.create.checklist_default {"name":"Standard"}',
      "Short",
    ]);
    fireEvent.change(select, { target: { value: "t-other" } });

    chooseProject();
    fireEvent.click(screen.getByRole("button", { name: "Create workshop" }));
    await act(async () => {
      await state.modalSubmit?.({ id: "i1", name: "NetSec", sequence_id: 14 });
    });
    expect(state.applyChecklist).toHaveBeenCalledWith("acme", "p1", "i1", "t-other");
    expect(onCreated).toHaveBeenCalledWith(expect.objectContaining({ id: "i1", project_identifier: "TRN" }));
  });

  it("offers no checklist when the workspace has templates but no default", async () => {
    state.templates = { results: [templates[1]] };
    render(
      <CreateWorkshop workspaceSlug="acme" title="" trainerIds={["trainer-1"]} disabled={false} onCreated={vi.fn()} />
    );
    const select = screen.getByLabelText("workshop_planner.create.checklist") as HTMLSelectElement;
    expect(select.value).toBe(NO_CHECKLIST);

    chooseProject();
    fireEvent.click(screen.getByRole("button", { name: "Create workshop" }));
    await act(async () => {
      await state.modalSubmit?.({ id: "i1", name: "NetSec", sequence_id: 14 });
    });
    expect(state.applyChecklist).not.toHaveBeenCalled();
  });

  it("offers no checklist choice when the workspace has no templates", () => {
    state.templates = { results: [] };
    render(
      <CreateWorkshop workspaceSlug="acme" title="" trainerIds={["trainer-1"]} disabled={false} onCreated={vi.fn()} />
    );
    expect(screen.queryByLabelText("workshop_planner.create.checklist")).toBeNull();
  });

  it("retries loading the project's types from a button", () => {
    state.types = { error: new Error("boom") };
    render(
      <CreateWorkshop workspaceSlug="acme" title="" trainerIds={["trainer-1"]} disabled={false} onCreated={vi.fn()} />
    );
    chooseProject();
    expect(screen.getByRole("alert").textContent).toContain("workshop_planner.create.types_failed");
    expect(screen.queryByText(/Choose the project again/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.retry" }));
    expect(state.mutateTypes).toHaveBeenCalled();
  });

  it("assigns the new Workshop to the trainer of the chosen time", () => {
    render(
      <CreateWorkshop
        workspaceSlug="acme"
        title="NetSec"
        trainerIds={["trainer-1"]}
        disabled={false}
        onCreated={vi.fn()}
      />
    );
    chooseProject();
    fireEvent.click(screen.getByRole("button", { name: "Create workshop" }));
    expect(state.modalData).toMatchObject({
      name: "NetSec",
      project_id: "p1",
      type_id: "type",
      assignee_ids: ["trainer-1"],
    });
  });

  it("says a trainer is needed instead of opening a form the server would refuse", () => {
    render(<CreateWorkshop workspaceSlug="acme" title="NetSec" trainerIds={[]} disabled={false} onCreated={vi.fn()} />);
    chooseProject();
    expect((screen.getByRole("button", { name: "Create workshop" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("workshop_planner.create.needs_trainer")).toBeTruthy();
    expect(state.modalData).toBeNull();
  });

  it("explains a project without Workshops", () => {
    state.types = { data: [{ id: "task", system_key: "task" }] };
    render(
      <CreateWorkshop workspaceSlug="acme" title="" trainerIds={["trainer-1"]} disabled={false} onCreated={vi.fn()} />
    );
    chooseProject();
    expect(screen.getByText(/This project does not offer Workshops/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Create workshop" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
