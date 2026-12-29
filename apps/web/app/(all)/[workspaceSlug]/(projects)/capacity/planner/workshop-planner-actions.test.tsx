// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TWorkshopPlanDraft } from "@/services/capacity.service";
import { WorkshopPlanner } from "./workshop-planner";

const state = vi.hoisted(() => ({
  reportCreated: (_issue: unknown): void => {},
  deleteDraft: vi.fn(),
  schedulePlan: vi.fn(),
  toast: vi.fn(),
  setSize: vi.fn(),
  mutateDrafts: vi.fn(),
  pages: [] as unknown[],
  error: undefined as unknown,
  toolbar: null as null | Record<string, unknown>,
}));

vi.mock("swr", () => ({ mutate: async () => {} }));
vi.mock("swr/infinite", () => ({
  default: () => ({
    data: state.pages,
    error: state.error,
    isValidating: false,
    size: state.pages.length,
    setSize: state.setSize,
    mutate: state.mutateDrafts,
  }),
}));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    deleteWorkshopPlanDraft = state.deleteDraft;
    scheduleWorkshopPlan = state.schedulePlan;
  },
}));
vi.mock("../shared/viewer-timezone", () => ({ useViewerTimezone: () => "UTC" }));
vi.mock("@plane/blocks/toast", () => ({ setToast: state.toast }));
// English strings, so the assertions read as the page does.
vi.mock("@plane/i18n", async () => {
  const { englishT } = await import("../shared/english.testing");
  return { useTranslation: () => ({ t: englishT }) };
});
vi.mock("react-router", () => ({
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => <a href={to}>{children}</a>,
}));
vi.mock("./create-workshop", () => ({
  CreateWorkshop: ({ time, onCreated }: { time?: { startsAt: string }; onCreated: (issue: unknown) => void }) => {
    state.reportCreated = onCreated;
    return (
      <button type="button" data-starts-at={time?.startsAt} onClick={() => onCreated(draft.issue)}>
        Create workshop
      </button>
    );
  },
}));
vi.mock("./workshop-picker", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./workshop-picker")>()),
  WorkshopPicker: ({ value, onChange }: { value: { name: string } | null; onChange: (issue: unknown) => void }) => (
    <button type="button" onClick={() => onChange({ ...draft.issue, id: "chosen", name: "Chosen" })}>
      Picked: {value?.name}
    </button>
  ),
}));
vi.mock("./plan-toolbar", () => ({
  PlanToolbar: (props: Record<string, unknown> & { drafts: TWorkshopPlanDraft[] }) => {
    state.toolbar = props;
    return (
      <div>
        <button type="button" onClick={() => (props.onSelect as (d: TWorkshopPlanDraft) => void)(props.drafts[0])}>
          select
        </button>
        <button type="button" onClick={props.onDelete as () => void}>
          delete
        </button>
      </div>
    );
  },
}));
vi.mock("@plane/blocks/dialog", () => ({
  ConfirmDialog: ({
    isOpen,
    title,
    content,
    handleSubmit,
  }: {
    isOpen: boolean;
    title: string;
    content: string;
    handleSubmit: () => void;
  }) =>
    isOpen ? (
      <div role="alertdialog" aria-label={title}>
        <p>{content}</p>
        <button type="button" onClick={handleSubmit}>
          confirm
        </button>
      </div>
    ) : null,
}));

const future = (hours: number) => new Date(Date.now() + hours * 3_600_000).toISOString();
const draft: TWorkshopPlanDraft = {
  id: "d1",
  revision: 2,
  title: "NetSec",
  duration_minutes: 240,
  preparation_minutes: 0,
  travel_before_minutes: 0,
  travel_after_minutes: 0,
  trainer_ids: ["t1"],
  issue_id: "i1",
  updated_at: "2026-03-10T09:00:00Z",
  issue: { id: "i1", name: "NetSec", sequence_id: 14, project_id: "p1", project_identifier: "TRN" },
  hold: {
    id: "h1",
    trainer_id: "t1",
    trainer_name: "Ada",
    workshop_starts_at: future(48),
    workshop_ends_at: future(52),
    blocked_starts_at: future(48),
    blocked_ends_at: future(52),
    expires_at: future(72),
    status: "active",
  },
};

const planner = () =>
  render(
    <WorkshopPlanner
      workspaceSlug="acme"
      trainers={[
        {
          trainer_id: "t1",
          display_name: "Ada",
          timezone: "UTC",
          availability_status: "fresh",
          intervals: [],
        } as never,
      ]}
      weekStart={new Date("2099-09-07T00:00:00Z")}
      weekEnd={new Date("2099-09-14T00:00:00Z")}
      onViewWeek={vi.fn()}
    />
  );

beforeEach(() => {
  state.pages = [{ results: [draft], count: 1, next_offset: null }];
  state.error = undefined;
  state.deleteDraft.mockReset().mockResolvedValue(undefined);
  state.toast.mockReset();
  state.setSize.mockReset();
  state.mutateDrafts.mockReset().mockResolvedValue(undefined);
});
afterEach(cleanup);

describe("workshop planner actions", () => {
  it("asks before deleting a plan, naming it and what its hold means", async () => {
    planner();
    fireEvent.click(screen.getByText("select"));
    fireEvent.click(screen.getByText("delete"));

    expect(state.deleteDraft).not.toHaveBeenCalled();
    const dialog = screen.getByRole("alertdialog", { name: "Delete “NetSec”?" });
    expect(dialog.textContent).toContain(
      "The plan is deleted, and any time it holds for a trainer is released for others to book. Sessions already scheduled from it stay on their work items."
    );

    await act(async () => {
      fireEvent.click(screen.getByText("confirm"));
    });
    expect(state.deleteDraft).toHaveBeenCalledWith("acme", "d1");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("says what scheduling did to the due dates of the checklist", async () => {
    state.schedulePlan.mockResolvedValue({
      revision: 3,
      issue: draft.issue,
      session: { id: "s1", starts_at: future(48), ends_at: future(52), trainer_ids: ["t1"] },
      checklist_dates: { changed: 12, due_today: 5 },
    });
    planner();
    fireEvent.click(screen.getByText("select"));
    fireEvent.click(screen.getByRole("button", { name: "Schedule workshop" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Confirm session" }));
    });

    const { message } = state.toast.mock.calls[0][0] as { message: string };
    expect(message).toContain(
      "12 checklist tasks have new due dates. 5 tasks were due before today. They are now due today."
    );
  });

  it("links the held plan's work item from the hold banner", () => {
    planner();
    fireEvent.click(screen.getByText("select"));
    const link = screen.getByText("Open TRN-14");
    expect(link.getAttribute("href")).toBe("/acme/browse/TRN-14/");
  });

  it("offers no second Create workshop for the one just created", () => {
    state.pages = [{ results: [{ ...draft, issue: null, issue_id: null }], count: 1, next_offset: null }];
    planner();
    fireEvent.click(screen.getByText("select"));
    fireEvent.click(screen.getByRole("button", { name: "Schedule workshop" }));
    const create = screen.getByText("Create workshop");
    expect(create.dataset.startsAt).toBe(draft.hold?.workshop_starts_at);
    fireEvent.click(create);
    expect(screen.queryByText("Create workshop")).toBeNull();
  });

  it("keeps the work item chosen before a created one is reported", () => {
    state.pages = [{ results: [{ ...draft, issue: null, issue_id: null }], count: 1, next_offset: null }];
    planner();
    fireEvent.click(screen.getByText("select"));
    fireEvent.click(screen.getByRole("button", { name: "Schedule workshop" }));
    fireEvent.click(screen.getAllByText(/^Picked:/)[0]);
    act(() => state.reportCreated(draft.issue));
    expect(screen.getAllByText(/^Picked:/)[0].textContent).toBe("Picked: Chosen");
  });

  it("passes the saved plans' paging and load failure to the toolbar", () => {
    state.pages = [{ results: [draft], count: 60, next_offset: 50 }];
    state.error = new Error("boom");
    planner();
    expect(state.toolbar).toMatchObject({ hasMore: true, loadError: true });
    const toolbar = state.toolbar as { onLoadMore: () => void; onRetry: () => void };
    toolbar.onLoadMore();
    expect(state.setSize).toHaveBeenCalledWith(2);
    toolbar.onRetry();
    expect(state.mutateDrafts).toHaveBeenCalled();
  });
});
