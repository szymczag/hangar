// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Dialog, DialogContent, DialogTitle } from "@makeplane/propel/components/dialog";
import type { TTrainerCapacity } from "@/services/capacity.service";
import { WorkshopPlanner } from "./workshop-planner";

vi.mock("swr", () => ({ mutate: async () => {} }));
vi.mock("swr/infinite", () => ({
  default: () => ({
    data: [{ results: [], count: 0, next_offset: null }],
    isValidating: false,
    size: 1,
    setSize: vi.fn(),
    mutate: vi.fn(),
  }),
}));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    holdWorkshopPlan = vi.fn();
  },
}));
vi.mock("../shared/viewer-timezone", () => ({ useViewerTimezone: () => "UTC" }));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@plane/blocks/dialog", () => ({ ConfirmDialog: () => null }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
  }),
}));
vi.mock("react-router", () => ({ Link: () => null }));
vi.mock("./plan-toolbar", () => ({ PlanToolbar: () => null }));
vi.mock("./workshop-picker", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./workshop-picker")>()),
  WorkshopPicker: () => null,
}));
/**
 * Stands in for the create-work-item dialog the real component opens: a
 * second Propel dialog nested in "Schedule workshop", configured as that
 * dialog is (no dismissal of its own; only its form closes it).
 */
vi.mock("./create-workshop", () => ({
  CreateWorkshop: () => {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Create workshop
        </button>
        {open && (
          <Dialog open disablePointerDismissal onOpenChange={() => {}}>
            <DialogContent size="lg">
              <DialogTitle>Create work item</DialogTitle>
              <input aria-label="Title" />
              <button type="button" onClick={() => setOpen(false)}>
                Discard
              </button>
            </DialogContent>
          </Dialog>
        )}
      </>
    );
  },
}));

const day = (hour: number) => new Date(Date.UTC(2099, 8, 7, hour)).toISOString();
const trainer = (id: string, name: string): TTrainerCapacity =>
  ({
    trainer_id: id,
    display_name: name,
    timezone: "UTC",
    availability_status: "fresh",
    intervals: [{ start: day(8), end: day(17), kind: "working" }],
  }) as TTrainerCapacity;

const planner = () =>
  render(
    <WorkshopPlanner
      workspaceSlug="acme"
      trainers={[trainer("t1", "Ada"), trainer("t2", "Grace")]}
      weekStart={new Date(Date.UTC(2099, 8, 7))}
      weekEnd={new Date(Date.UTC(2099, 8, 14))}
      onViewWeek={vi.fn()}
    />
  );
const wait = () => act(() => new Promise((resolve) => setTimeout(resolve, 50)));

afterEach(cleanup);

describe("workshop planner accessibility", () => {
  it("names each trainer's When? button after the trainer, outside the checkbox label", () => {
    planner();
    const when = screen.getByRole("button", { name: 'workshop_planner.trainers.when {"name":"Ada"}' });
    expect(when.textContent).toBe("When?");
    expect(when.closest("label")).toBeNull();
    expect(screen.getByRole("button", { name: 'workshop_planner.trainers.when {"name":"Grace"}' })).toBeTruthy();

    // Pressing it searches; it no longer toggles a checkbox it used to sit inside.
    const ada = screen.getByRole("checkbox", { name: "Ada" });
    expect(ada.getAttribute("aria-checked")).toBe("true");
    fireEvent.click(when);
    expect(ada.getAttribute("aria-checked")).toBe("true");
  });

  it("gives each slot card's buttons the slot's trainer, date and time", () => {
    planner();
    const reserve = screen.getAllByRole("button", { name: /^workshop_planner\.slots\.reserve / });
    const schedule = screen.getAllByRole("button", { name: /^workshop_planner\.slots\.schedule / });
    expect(reserve.length).toBeGreaterThan(1);
    expect(schedule).toHaveLength(reserve.length);
    // Every card's buttons are told apart by name, not only by position.
    const names = reserve.map((button) => button.getAttribute("aria-label"));
    expect(new Set(names).size).toBe(names.length);
    const first = JSON.parse(names[0]!.replace("workshop_planner.slots.reserve ", "")) as Record<string, string>;
    expect(first).toMatchObject({ trainer: expect.any(String), day: expect.any(String) });
    expect(first.start).toMatch(/\d/);
    expect(first.end).toMatch(/\d/);
    expect(reserve[0].textContent).toContain("Reserve for 72 hours");
  });

  it("keeps the schedule dialog open under the nested create dialog and returns focus to its opener", async () => {
    planner();
    fireEvent.click(screen.getAllByRole("button", { name: /^workshop_planner\.slots\.schedule / })[0]);
    await wait();
    const scheduleDialog = screen.getByRole("dialog", { name: "Schedule workshop" });
    const opener = within(scheduleDialog).getByRole("button", { name: "Create workshop" });
    opener.focus();
    fireEvent.click(opener);
    await wait();

    const title = screen.getByRole("textbox", { name: "Title" });
    title.focus();
    fireEvent.keyDown(title, { key: "Escape" });
    await wait();
    // Escape in the nested dialog does not reach the one beneath it.
    expect(screen.getByRole("dialog", { name: "Create work item" })).toBeTruthy();
    // The dialog beneath is inert while the nested one is open, so it is looked up hidden.
    expect(screen.getByRole("dialog", { name: "Schedule workshop", hidden: true })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Create work item" })).toBeNull());
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Create workshop" }));

    // With nothing nested, Escape closes the schedule dialog itself.
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Schedule workshop" })).toBeNull());
  });
});
