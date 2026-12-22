// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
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

  it("counts a subtask's due date from the workshop in translated words", () => {
    render(<WorkshopTemplatesSettingsPage />);
    fireEvent.click(
      screen.getByRole("button", { name: 'workshop_planner.templates.default_label {"name":"Standard"}' })
    );
    expect(screen.getByText('workshop_planner.templates.offset_before {"count":7}')).toBeTruthy();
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
