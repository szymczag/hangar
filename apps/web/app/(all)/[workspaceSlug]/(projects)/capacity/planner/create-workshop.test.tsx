// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CreateWorkshop } from "./create-workshop";

const state = vi.hoisted(() => ({
  types: {} as { data?: unknown; error?: unknown },
  mutateTypes: vi.fn(),
  fetchProject: vi.fn(),
  modalSubmit: null as null | ((issue: { id: string; name: string; sequence_id: number }) => Promise<void>),
  modalData: null as null | Record<string, unknown>,
  modalTime: undefined as { startsAt: string } | undefined,
}));
vi.mock("swr", () => ({
  default: (key: unknown[] | null, fetcher: () => unknown) => {
    if (key?.[0] === "planner-workshop-project") {
      void fetcher();
      return {};
    }
    return { ...(key ? state.types : {}), isValidating: false, mutate: state.mutateTypes };
  },
}));
vi.mock("@/plane-web/services/issue-type.service", () => ({ issueTypeService: { getIssueTypes: vi.fn() } }));
vi.mock("@/hooks/store/use-project", () => ({
  useProject: () => ({
    joinedProjectIds: ["p1"],
    getProjectById: () => ({ name: "Training", identifier: "TRN" }),
    fetchProjectDetails: state.fetchProject,
  }),
}));
// English strings, so the assertions read as the page does.
vi.mock("@plane/i18n", async () => {
  const { englishT } = await import("../shared/english.testing");
  return { useTranslation: () => ({ t: englishT }) };
});
vi.mock("@/components/issues/issue-modal/modal", () => ({
  CreateUpdateIssueModal: ({
    onSubmit,
    data,
    workshopTime,
  }: {
    onSubmit: typeof state.modalSubmit;
    data: Record<string, unknown>;
    workshopTime?: { startsAt: string };
  }) => {
    state.modalSubmit = onSubmit;
    state.modalData = data;
    state.modalTime = workshopTime;
    return <p>modal</p>;
  },
}));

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
  state.mutateTypes.mockReset();
  state.modalSubmit = null;
  state.modalData = null;
});
afterEach(cleanup);

// Each test drives the real Propel select, which costs a few hundred milliseconds
// per choice on a busy CI runner, and the first DOM test in the file also pays
// the one-time render warm-up. Keep each test to at most two choices so it stays
// well inside the default timeout.
describe("create workshop", () => {
  it("creates once and hands over the new Workshop; the dialog itself asks for the checklist", async () => {
    const onCreated = vi.fn();
    render(
      <CreateWorkshop
        workspaceSlug="acme"
        title="NetSec"
        trainerIds={["trainer-1"]}
        time={{ startsAt: "2027-02-01T08:00:00Z", endsAt: "2027-02-01T12:00:00Z" }}
        disabled={false}
        onCreated={onCreated}
      />
    );
    expect(screen.queryByRole("combobox", { name: "Checklist" })).toBeNull();
    await chooseProject();
    fireEvent.click(screen.getByRole("button", { name: "Create workshop" }));
    expect(state.modalTime?.startsAt).toBe("2027-02-01T08:00:00Z");
    // Its time zone is not in the list of projects.
    expect(state.fetchProject).toHaveBeenCalledWith("acme", "p1");
    await act(async () => {
      await state.modalSubmit?.({ id: "i1", name: "NetSec", sequence_id: 14 });
    });
    expect(onCreated).toHaveBeenCalledWith(expect.objectContaining({ id: "i1", project_identifier: "TRN" }));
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
