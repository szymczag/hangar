// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WorkshopTemplatesSettingsPage from "./page";

const state = vi.hoisted(() => ({
  templates: [] as unknown[],
  mutate: vi.fn(),
  service: {
    createChecklistTemplate: vi.fn(),
    updateChecklistTemplate: vi.fn(),
    deleteChecklistTemplate: vi.fn(),
  },
}));
vi.mock("react-router", () => ({ useParams: () => ({ workspaceSlug: "acme" }) }));
vi.mock("swr", () => ({
  default: (key: string | null) =>
    key?.startsWith("WORKSHOP_CHECKLIST_TEMPLATES_")
      ? { data: { results: state.templates }, mutate: state.mutate, isLoading: false }
      : key?.startsWith("WORKSHOP_ROLES_")
        ? { data: { results: [] }, mutate: vi.fn() }
        : { data: undefined },
}));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    createChecklistTemplate = state.service.createChecklistTemplate;
    updateChecklistTemplate = state.service.updateChecklistTemplate;
    deleteChecklistTemplate = state.service.deleteChecklistTemplate;
  },
}));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: true } }),
}));
vi.mock("@/hooks/store/use-member", () => ({
  useMember: () => ({
    workspace: { fetchWorkspaceMembers: vi.fn(), workspaceMemberIds: [], getWorkspaceMemberDetails: () => undefined },
  }),
}));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
  }),
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@/components/core/page-title", () => ({ PageHead: () => null }));
vi.mock("@/components/auth-screens/not-authorized-view", () => ({ NotAuthorizedView: () => <p>Not authorized</p> }));
vi.mock("@/components/settings/content-wrapper", () => ({
  SettingsContentWrapper: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("@/components/settings/heading", () => ({
  SettingsHeading: ({ title }: { title: string }) => <h2>{title}</h2>,
}));
vi.mock("@plane/blocks/dialog", () => ({
  ConfirmDialog: ({ isOpen, handleSubmit }: { isOpen: boolean; handleSubmit: () => void }) =>
    isOpen ? (
      <button type="button" onClick={handleSubmit}>
        confirm delete
      </button>
    ) : null,
}));

const template = {
  id: "t1",
  name: "Standard",
  is_default: true,
  items: [
    {
      id: "item",
      position: 0,
      title: "Book the room",
      description: "",
      assignee_id: null,
      assignee_mode: "unassigned",
      role_id: null,
      offset_days: -7,
    },
  ],
};

const withOffsets = (...offsets: number[]) => ({
  ...template,
  items: offsets.map((offset_days, position) =>
    Object.assign({}, template.items[0], { id: `item-${position}`, position, offset_days })
  ),
});

const T = "workshop_planner.templates";
const field = (label: string, index: number) =>
  `${T}.subtask_field ${JSON.stringify({ label: `${T}.${label}`, index })}`;
const daysInput = (index = 1) =>
  screen.queryByRole("spinbutton", { name: field("offset_days", index) }) as HTMLInputElement | null;
const direction = (index = 1) => screen.getByRole("combobox", { name: field("offset_direction", index) });
const openTemplate = () =>
  fireEvent.click(screen.getByRole("button", { name: `${T}.default_label {"name":"Standard"}` }));
const savedOffsets = () =>
  (state.service.updateChecklistTemplate.mock.calls[0][2] as { items: { offset_days: number }[] }).items.map(
    (item) => item.offset_days
  );

const nameInput = () => screen.getByLabelText(/workshop_planner\.templates\.name\b/) as HTMLInputElement;
const saveButton = () => screen.getByRole("button", { name: "workshop_planner.templates.save" }) as HTMLButtonElement;

beforeEach(() => {
  state.templates = [template];
  state.mutate.mockReset().mockResolvedValue(undefined);
  for (const fn of Object.values(state.service)) fn.mockReset();
});
afterEach(cleanup);

describe("workshop checklist templates", () => {
  it("does not save a template without a name", () => {
    render(<WorkshopTemplatesSettingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.templates.new" }));

    expect(saveButton().disabled).toBe(true);
    expect(screen.getByText("workshop_planner.templates.name_required")).toBeTruthy();

    fireEvent.change(nameInput(), { target: { value: "   " } });
    expect(saveButton().disabled).toBe(true);

    fireEvent.change(nameInput(), { target: { value: "Short" } });
    expect(saveButton().disabled).toBe(false);
    expect(screen.queryByText("workshop_planner.templates.name_required")).toBeNull();
  });

  it("saves the trimmed name", async () => {
    state.service.createChecklistTemplate.mockResolvedValue({ id: "t2" });
    render(<WorkshopTemplatesSettingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.templates.new" }));
    fireEvent.change(nameInput(), { target: { value: "  Short  " } });
    await act(async () => {
      fireEvent.click(saveButton());
    });
    expect(state.service.createChecklistTemplate).toHaveBeenCalledWith(
      "acme",
      expect.objectContaining({ name: "Short" })
    );
  });

  it("closes the editor when the open template is deleted", async () => {
    state.service.deleteChecklistTemplate.mockResolvedValue(undefined);
    render(<WorkshopTemplatesSettingsPage />);
    fireEvent.click(
      screen.getByRole("button", { name: 'workshop_planner.templates.default_label {"name":"Standard"}' })
    );
    expect(nameInput().value).toBe("Standard");

    fireEvent.click(screen.getByRole("button", { name: 'workshop_planner.templates.delete {"name":"Standard"}' }));
    await act(async () => {
      fireEvent.click(screen.getByText("confirm delete"));
    });
    expect(state.service.deleteChecklistTemplate).toHaveBeenCalledWith("acme", "t1");
    expect(screen.queryByLabelText(/workshop_planner\.templates\.name\b/)).toBeNull();
    expect(screen.queryByRole("button", { name: "workshop_planner.templates.save" })).toBeNull();
  });
});

describe("a subtask's due date", () => {
  beforeEach(() => {
    state.service.updateChecklistTemplate.mockResolvedValue({ id: "t1" });
    state.service.createChecklistTemplate.mockResolvedValue({ id: "t2" });
  });

  it("never turns a typed minus into days after the workshop", async () => {
    const user = userEvent.setup();
    render(<WorkshopTemplatesSettingsPage />);
    openTemplate();
    const days = screen.getAllByRole("spinbutton")[0];
    await user.clear(days);
    await user.type(days, "-10");
    await user.click(saveButton());
    for (const [, , payload] of state.service.updateChecklistTemplate.mock.calls)
      expect(payload.items[0].offset_days).toBe(-10);
  });

  it("starts as days before, and saves a typed number as such", async () => {
    const user = userEvent.setup();
    render(<WorkshopTemplatesSettingsPage />);
    await user.click(screen.getByRole("button", { name: `${T}.new` }));
    expect(daysInput()?.value).toBe("7");
    expect(direction().textContent).toContain(`${T}.offset_before {"count":7}`);

    await user.clear(daysInput()!);
    expect(daysInput()?.value).toBe("");
    await user.type(daysInput()!, "14");
    await user.type(nameInput(), "Short");
    await user.click(saveButton());
    expect(state.service.createChecklistTemplate.mock.calls[0][1].items[0]).toEqual({
      position: 0,
      title: "",
      description: "",
      assignee_id: null,
      assignee_mode: "unassigned",
      role_id: null,
      offset_days: -14,
    });
  });

  it("saves days after and the day itself, which has no number", async () => {
    const user = userEvent.setup();
    state.templates = [withOffsets(-7, -7)];
    render(<WorkshopTemplatesSettingsPage />);
    openTemplate();
    await user.click(direction(1));
    await user.click(await screen.findByRole("option", { name: `${T}.offset_after {"count":7}` }));
    await user.click(direction(2));
    await user.click(await screen.findByRole("option", { name: /offset_same_day/ }));
    expect(daysInput(1)?.value).toBe("7");
    expect(daysInput(2)).toBeNull();
    await user.click(saveButton());
    expect(savedOffsets()).toEqual([7, 0]);
  });

  it("opens and saves existing templates unchanged", async () => {
    const user = userEvent.setup();
    state.templates = [withOffsets(-365, -1, 0, 1, 365)];
    render(<WorkshopTemplatesSettingsPage />);
    openTemplate();
    expect([1, 2, 3, 4, 5].map((index) => daysInput(index)?.value)).toEqual(["365", "1", undefined, "1", "365"]);
    await user.click(saveButton());
    expect(savedOffsets()).toEqual([-365, -1, 0, 1, 365]);
  });

  it.each(["", "0", "366", "1.5", "-7"])("does not save %j as a number of days, and says why", async (typed) => {
    const user = userEvent.setup();
    state.templates = [withOffsets(-3, -7)];
    render(<WorkshopTemplatesSettingsPage />);
    openTemplate();
    await user.clear(daysInput(2)!);
    expect(screen.queryByText(`${T}.offset_days_invalid`)).toBeNull();
    if (typed) await user.type(daysInput(2)!, typed);
    await user.click(saveButton());

    expect(state.service.updateChecklistTemplate).not.toHaveBeenCalled();
    expect(screen.getAllByText(`${T}.offset_days_invalid`)).toHaveLength(1);
    expect(daysInput(2)?.getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(daysInput(2));

    await user.clear(daysInput(2)!);
    await user.type(daysInput(2)!, "8");
    expect(screen.queryByText(`${T}.offset_days_invalid`)).toBeNull();
    await user.click(saveButton());
    expect(savedOffsets()).toEqual([-3, -8]);
  });

  it("names each row's fields after the row", () => {
    state.templates = [withOffsets(-3, -7)];
    render(<WorkshopTemplatesSettingsPage />);
    openTemplate();
    for (const index of [1, 2]) {
      screen.getByRole("textbox", { name: `${T}.subtask_number {"index":${index}}` });
      screen.getByRole("combobox", { name: field("assigned_to", index) });
      expect(daysInput(index)).not.toBeNull();
      direction(index);
    }
  });
});
