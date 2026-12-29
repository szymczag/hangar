// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TWorkshopSchedule } from "@/services/capacity.service";
import { WorkshopSessionsCollapsible } from "./root";

const state = vi.hoisted(() => ({
  data: undefined as TWorkshopSchedule | null | undefined,
  locale: "en",
  mutate: vi.fn(),
  toast: vi.fn(),
  fetchSubIssues: vi.fn(),
  service: {
    saveWorkshopSchedule: vi.fn(),
    deleteWorkshopSchedule: vi.fn(),
    resyncWorkshopCalendar: vi.fn(),
    getWorkshopSchedule: vi.fn(),
  },
}));

vi.mock("swr", () => ({
  default: () => ({ data: state.data, error: undefined, isLoading: false, mutate: state.mutate }),
}));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    saveWorkshopSchedule = state.service.saveWorkshopSchedule;
    deleteWorkshopSchedule = state.service.deleteWorkshopSchedule;
    resyncWorkshopCalendar = state.service.resyncWorkshopCalendar;
    getWorkshopSchedule = state.service.getWorkshopSchedule;
  },
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: state.toast }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
    currentLocale: state.locale,
  }),
}));
vi.mock("@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/viewer-timezone", () => ({
  useViewerTimezone: () => "Europe/Warsaw",
}));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({ subIssues: { fetchSubIssues: state.fetchSubIssues } }),
}));
vi.mock("@/hooks/store/use-member", () => ({
  useMember: () => ({ getUserDetails: (id: string) => ({ display_name: id === "t1" ? "Ada" : id }) }),
}));
vi.mock("@/plane-web/hooks/use-issue-types", () => ({
  useIssueTypes: () => ({ getTypeById: () => ({ system_key: "workshop" }) }),
}));
vi.mock("react-router", () => ({
  Link: ({ to, children, className }: { to: string; children: React.ReactNode; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));
vi.mock("@plane/blocks/dialog", () => ({
  ConfirmDialog: ({
    isOpen,
    title,
    content,
    handleSubmit,
    primaryButtonText,
  }: {
    isOpen: boolean;
    title: string;
    content: string;
    handleSubmit: () => void;
    primaryButtonText: { default: string };
  }) =>
    isOpen ? (
      <div role="alertdialog" aria-label={title}>
        <p>{content}</p>
        <button type="button" onClick={handleSubmit}>
          {primaryButtonText.default}
        </button>
      </div>
    ) : null,
}));

const schedule = (startsAt: string, endsAt: string): TWorkshopSchedule => ({
  issue_id: "issue",
  starts_at: startsAt,
  ends_at: endsAt,
  preparation_minutes: 0,
  travel_before_minutes: 0,
  travel_after_minutes: 0,
  sessions: [
    {
      id: "s1",
      starts_at: startsAt,
      ends_at: endsAt,
      preparation_minutes: 0,
      travel_before_minutes: 0,
      travel_after_minutes: 0,
      trainer_ids: ["t1"],
    },
  ],
});

const widget = (disabled = false, hasUndatedSubItems = false) => (
  <WorkshopSessionsCollapsible
    workspaceSlug="acme"
    projectId="project"
    issueId="issue"
    issueTypeId="type"
    assigneeIds={["t1"]}
    disabled={disabled}
    hasUndatedSubItems={hasUndatedSubItems}
  />
);

const startsInput = () =>
  screen.getByLabelText(
    'workshop_planner.sessions.row.starts_aria {"index":1,"timezone":"Europe/Warsaw"}'
  ) as HTMLInputElement;

beforeEach(() => {
  state.data = schedule("2026-03-10T08:00:00Z", "2026-03-10T12:00:00Z");
  state.mutate.mockReset().mockResolvedValue(undefined);
  state.toast.mockReset();
  state.fetchSubIssues.mockReset().mockResolvedValue(undefined);
  state.locale = "en";
  for (const fn of Object.values(state.service)) fn.mockReset();
});

afterEach(cleanup);

describe("workshop sessions widget", () => {
  it("shows times in the viewer's zone, not the browser's", () => {
    render(widget());
    expect(startsInput().value).toBe("2026-03-10T09:00");
  });

  it("asks before removing every session, and says what goes", async () => {
    state.service.deleteWorkshopSchedule.mockResolvedValue(undefined);
    render(widget());

    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.remove_all.button" }));
    expect(state.service.deleteWorkshopSchedule).not.toHaveBeenCalled();
    const dialog = screen.getByRole("alertdialog", { name: "workshop_planner.sessions.remove_all.title" });
    expect(dialog.textContent).toContain("workshop_planner.sessions.remove_all.content");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.remove_all.confirm" }));
    });
    expect(state.service.deleteWorkshopSchedule).toHaveBeenCalledWith("acme", "project", "issue");
  });

  it("keeps unsaved edits when the schedule is refreshed in the background", () => {
    const { rerender } = render(widget());
    expect(screen.getByRole("status").textContent).toBe("");

    fireEvent.change(startsInput(), { target: { value: "2026-03-10T10:00" } });
    expect(screen.getByRole("status").textContent).toBe("workshop_planner.sessions.unsaved");

    state.data = schedule("2026-03-11T08:00:00Z", "2026-03-11T12:00:00Z");
    rerender(widget());
    expect(startsInput().value).toBe("2026-03-10T10:00");
    expect(screen.getByRole("status").textContent).toBe("workshop_planner.sessions.unsaved");
  });

  it("follows the server while nothing has been edited", () => {
    const { rerender } = render(widget());
    state.data = schedule("2026-03-11T08:00:00Z", "2026-03-11T12:00:00Z");
    rerender(widget());
    expect(startsInput().value).toBe("2026-03-11T09:00");
  });

  it("saves instants in the viewer's zone and is clean again afterwards", async () => {
    state.service.saveWorkshopSchedule.mockResolvedValue(undefined);
    const { rerender } = render(widget());
    fireEvent.change(startsInput(), { target: { value: "2026-03-10T10:00" } });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.save" }));
    });
    expect(state.service.saveWorkshopSchedule.mock.calls[0][3].sessions[0].starts_at).toBe("2026-03-10T09:00:00.000Z");

    state.data = schedule("2026-03-10T09:00:00Z", "2026-03-10T12:00:00Z");
    rerender(widget());
    expect(screen.getByRole("status").textContent).toBe("");
    expect(startsInput().value).toBe("2026-03-10T10:00");
  });

  it("shows why the server refused a double booking", async () => {
    state.service.saveWorkshopSchedule.mockRejectedValue({
      error: "Session 1 collides with something already booked for Ada.",
    });
    render(widget());

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.save" }));
    });
    expect(state.toast).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "error",
        message: 'workshop_planner.sessions.save_failed.double_booked {"session":1,"trainer":"Ada"}',
      })
    );
  });

  it("shows why the calendar retry was refused", async () => {
    state.data = {
      ...schedule("2026-03-10T08:00:00Z", "2026-03-10T12:00:00Z"),
      sessions: [
        {
          ...schedule("2026-03-10T08:00:00Z", "2026-03-10T12:00:00Z").sessions[0],
          calendar_sync: [{ trainer_id: "t1", state: "failed", last_error_code: "", synced_at: null }],
        },
      ],
    };
    state.service.resyncWorkshopCalendar.mockRejectedValue({ error: "Calendar write-back is disabled." });
    render(widget());

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.retry_calendar" }));
    });
    expect(state.toast).toHaveBeenCalledWith(
      expect.objectContaining({ message: "workshop_planner.sessions.retry_failed.writeback_disabled" })
    );
  });

  it("links to the planner for people who can edit", () => {
    render(widget());
    expect(screen.getByText("workshop_planner.sessions.open_planner").getAttribute("href")).toBe(
      "/acme/capacity/planner/"
    );
  });

  it("does not invite a read-only viewer to add a session", () => {
    state.data = null;
    render(widget(true));
    expect(screen.getByText("workshop_planner.sessions.empty_read_only")).toBeTruthy();
    expect(screen.queryByText("workshop_planner.sessions.empty")).toBeNull();
    expect(screen.queryByText("workshop_planner.sessions.open_planner")).toBeNull();
  });
});

describe("the due dates of the checklist", () => {
  const save = async () => {
    render(widget());
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.save" }));
    });
  };

  it("loads the tasks again and says what changed", async () => {
    state.service.saveWorkshopSchedule.mockResolvedValue({ checklist_dates: { changed: 12, due_today: 5 } });
    await save();

    expect(state.fetchSubIssues).toHaveBeenCalledWith("acme", "project", "issue");
    expect(state.toast).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "success",
        message:
          'workshop_planner.checklist_dates.changed {"count":12} workshop_planner.checklist_dates.due_today {"count":5}',
      })
    );
  });

  it("speaks of the sessions when no due date changed", async () => {
    state.service.saveWorkshopSchedule.mockResolvedValue({ checklist_dates: { changed: 0, due_today: 0 } });
    await save();

    expect(state.toast).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'workshop_planner.sessions.saved.message {"count":1}' })
    );
  });

  it("does not call a saved schedule failed when the tasks do not load", async () => {
    state.service.saveWorkshopSchedule.mockResolvedValue({ checklist_dates: { changed: 1, due_today: 0 } });
    state.fetchSubIssues.mockRejectedValue(new Error("offline"));
    await save();

    expect(state.toast).toHaveBeenCalledTimes(1);
    expect(state.toast).toHaveBeenCalledWith(expect.objectContaining({ type: "success" }));
  });

  it("loads the tasks again after the schedule is removed", async () => {
    state.service.deleteWorkshopSchedule.mockResolvedValue(undefined);
    render(widget());
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.remove_all.button" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "workshop_planner.sessions.remove_all.confirm" }));
    });

    expect(state.fetchSubIssues).toHaveBeenCalledWith("acme", "project", "issue");
  });

  it("says when the dates come, while there is no schedule and a task has no date", () => {
    const later = "workshop_planner.checklist_dates.later";
    state.data = null;
    const { rerender } = render(widget(false, true));
    expect(screen.getByText(later)).toBeTruthy();

    rerender(widget(false, false));
    expect(screen.queryByText(later)).toBeNull();

    state.data = schedule("2026-03-10T08:00:00Z", "2026-03-10T12:00:00Z");
    rerender(widget(false, true));
    expect(screen.queryByText(later)).toBeNull();
  });
});

describe("workshop sessions widget dates", () => {
  it("formats the blocked span in the app language, not the browser's", () => {
    state.locale = "pl";
    render(widget());
    expect(screen.getByText(/workshop_planner\.sessions\.row\.blocks /).textContent).toContain(
      '"from":"10 mar 2026, 09:00"'
    );
  });
});
