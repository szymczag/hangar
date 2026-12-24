// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
// English strings, so the assertions read as the page does.
vi.mock("@plane/i18n", async () => {
  const { englishT } = await import("../shared/english.testing");
  return { useTranslation: () => ({ t: englishT }) };
});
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

// While a list is open the page behind it is inert, so triggers are looked up hidden too.
const field = (name: string) => screen.getByRole("combobox", { name, hidden: true });
/** A whole pointer press: with a value already chosen, the list acts on the press, not on a bare click. */
const press = (element: HTMLElement) => {
  fireEvent.pointerMove(element);
  fireEvent.pointerDown(element);
  fireEvent.mouseDown(element);
  fireEvent.pointerUp(element);
  fireEvent.mouseUp(element);
  fireEvent.click(element);
};
const choose = async (name: string, option: string) => {
  fireEvent.click(field(name));
  press(await screen.findByRole("option", { name: option }));
  await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
};
const chooseProject = () => choose("Create a new workshop in", "Training");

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
    await applyChosenChecklist("acme", "p1", "i1", "t-other", (key: string) => key);
    expect(state.applyChecklist).toHaveBeenCalledWith("acme", "p1", "i1", "t-other");
  });

  it("applies nothing when the coordinator chose no checklist", async () => {
    await applyChosenChecklist("acme", "p1", "i1", NO_CHECKLIST, (key: string) => key);
    expect(state.applyChecklist).not.toHaveBeenCalled();
  });

  it("leaves the choice to the server when the templates could not be listed", async () => {
    await applyChosenChecklist("acme", "p1", "i1", DEFAULT_CHECKLIST, (key: string) => key);
    expect(state.applyChecklist).toHaveBeenCalledWith("acme", "p1", "i1", undefined);
  });

  it("does not fail the creation when the template is gone", async () => {
    state.applyChecklist.mockRejectedValue({ error: "Not found." });
    await expect(applyChosenChecklist("acme", "p1", "i1", "t-other", (key: string) => key)).resolves.toBeUndefined();
  });

  it("warns when the template named people the project cannot hold", async () => {
    state.applyChecklist.mockResolvedValue({ created: [], skipped_assignees: ["u1"] });
    await applyChosenChecklist("acme", "p1", "i1", "t-other", (key: string) => key);
    expect(state.toast).toHaveBeenCalledWith(expect.objectContaining({ type: "warning" }));
  });
});

// Each test drives the real Propel select, which costs a few hundred milliseconds
// per choice on a busy CI runner, and the first DOM test in the file also pays
// the one-time render warm-up. Keep each test to at most two choices so it stays
// well inside the default timeout.
describe("create workshop", () => {
  it("preselects the default template and lists the others after it", async () => {
    render(
      <CreateWorkshop
        workspaceSlug="acme"
        title="NetSec"
        trainerIds={["trainer-1"]}
        disabled={false}
        onCreated={vi.fn()}
      />
    );
    const checklist = "Checklist";
    expect(field(checklist).textContent).toContain("Standard (default)");
    fireEvent.click(field(checklist));
    expect((await screen.findAllByRole("option")).map((option) => option.textContent)).toEqual([
      "Standard (default)",
      "Short",
    ]);
  });

  it("applies the template chosen instead of the default", async () => {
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
    await choose("Checklist", "Short");
    await chooseProject();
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
    expect(field("Checklist").textContent).toContain("No checklist");

    await chooseProject();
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
    expect(screen.queryByRole("combobox", { name: "Checklist" })).toBeNull();
  });

  it("retries loading the project's types from a button", async () => {
    state.types = { error: new Error("boom") };
    render(
      <CreateWorkshop workspaceSlug="acme" title="" trainerIds={["trainer-1"]} disabled={false} onCreated={vi.fn()} />
    );
    await chooseProject();
    expect(screen.getByRole("alert").textContent).toContain("Workshop types could not be loaded.");
    expect(screen.queryByText(/Choose the project again/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.mutateTypes).toHaveBeenCalled();
  });

  it("assigns the new Workshop to the trainer of the chosen time", async () => {
    render(
      <CreateWorkshop
        workspaceSlug="acme"
        title="NetSec"
        trainerIds={["trainer-1"]}
        disabled={false}
        onCreated={vi.fn()}
      />
    );
    await chooseProject();
    fireEvent.click(screen.getByRole("button", { name: "Create workshop" }));
    expect(state.modalData).toMatchObject({
      name: "NetSec",
      project_id: "p1",
      type_id: "type",
      assignee_ids: ["trainer-1"],
    });
  });

  it("says a trainer is needed instead of opening a form the server would refuse", async () => {
    render(<CreateWorkshop workspaceSlug="acme" title="NetSec" trainerIds={[]} disabled={false} onCreated={vi.fn()} />);
    await chooseProject();
    expect((screen.getByRole("button", { name: "Create workshop" }) as HTMLButtonElement).disabled).toBe(true);
    expect(
      screen.getByText("Choose a time with a trainer first. A new Workshop is assigned to the trainer who delivers it.")
    ).toBeTruthy();
    expect(state.modalData).toBeNull();
  });

  it("explains a project without Workshops", async () => {
    state.types = { data: [{ id: "task", system_key: "task" }] };
    render(
      <CreateWorkshop workspaceSlug="acme" title="" trainerIds={["trainer-1"]} disabled={false} onCreated={vi.fn()} />
    );
    await chooseProject();
    expect(screen.getByText(/This project does not offer Workshops/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Create workshop" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
