// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useWorkItemChecklist } from "@/hooks/use-workshop-checklist";
import { WorkshopChecklistField } from "./checklist-field";

const state = vi.hoisted(() => ({
  isEnabled: true,
  templates: undefined as { results: unknown[] } | undefined,
  error: undefined as unknown,
  onLoadingSlow: undefined as (() => void) | undefined,
  keys: [] as unknown[],
  mutate: vi.fn(),
}));
vi.mock("swr", () => ({
  default: (key: string | null, _fetcher: unknown, options?: { onLoadingSlow?: () => void }) => {
    if (key) state.keys.push(key);
    if (key?.startsWith("WORKSHOP_CHECKLIST_TEMPLATES")) {
      state.onLoadingSlow = options?.onLoadingSlow;
      return { data: state.templates, error: state.error, mutate: state.mutate };
    }
    if (key?.startsWith("WORKSHOP_ROLES")) return { data: { results: [{ id: "role", name: "Streaming" }] } };
    return { mutate: state.mutate };
  },
}));
vi.mock("@/services/capacity.service", () => ({ CapacityService: vi.fn() }));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: state.isEnabled } }),
}));
vi.mock("@/hooks/store/use-member", () => ({
  useMember: () => ({ getUserDetails: (id: string) => (id === "anna" ? { display_name: "Anna" } : undefined) }),
}));
vi.mock("@/plane-web/hooks/use-issue-types", () => ({
  useIssueTypes: () => ({
    getTypeById: (id: string) => (id === "workshop" ? { system_key: "workshop" } : { system_key: "task" }),
  }),
}));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) => (values ? `${key} ${JSON.stringify(values)}` : key),
    currentLocale: "en",
  }),
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));

const item = (id: string, offset: number, rest: object = {}) => ({
  id,
  title: id,
  offset_days: offset,
  position: 0,
  assignee_mode: "unassigned",
  assignee_id: null,
  role_id: null,
  ...rest,
});
const short = { id: "short", name: "Short", is_default: false, items: [item("One", 0)] };
const online = {
  id: "online",
  name: "Online",
  is_default: true,
  items: [
    item("Report", 2, { assignee_mode: "workshop_trainer" }),
    item("Room", -30, { assignee_mode: "fixed", assignee_id: "anna" }),
    item("Stream", -1, { assignee_mode: "role", role_id: "role" }),
  ],
};

beforeEach(() => {
  state.isEnabled = true;
  state.templates = { results: [short, online] };
  state.error = undefined;
  state.keys = [];
  state.mutate.mockReset();
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.useRealTimers();
});

describe("useWorkItemChecklist", () => {
  const args = {
    workspaceSlug: "acme",
    projectId: "project",
    typeId: "workshop",
    data: undefined,
    isDraft: false,
    moveToIssue: false,
    isReplacedByCopy: false,
  };
  const use = (changes: object = {}) => renderHook(() => useWorkItemChecklist({ ...args, ...changes })).result;

  it("names the default until another choice, and null for none", () => {
    const hook = use();
    expect(hook.current.payload).toEqual({ checklist_template_id: "online" });
    act(() => hook.current.setValue("short"));
    expect(hook.current.payload).toEqual({ checklist_template_id: "short" });
    act(() => hook.current.setValue(null));
    expect(hook.current.payload).toEqual({ checklist_template_id: null });
  });

  it("chooses none when no template is the default", () => {
    state.templates = { results: [short] };
    expect(use().current.payload).toEqual({ checklist_template_id: null });
  });

  it("leaves it to the server while the list is unknown or empty", () => {
    state.templates = undefined;
    expect(use().current.payload).toEqual({});
    state.templates = { results: [] };
    expect(use().current.payload).toEqual({});
  });

  it("asks for nothing unless saving makes a Workshop", () => {
    state.isEnabled = false;
    state.error = new Error("Not found");
    expect(use().current).toMatchObject({ templates: [], payload: {}, retry: undefined });
    state.error = undefined;
    state.isEnabled = true;
    expect(use({ typeId: "task" }).current.payload).toEqual({});
    expect(use({ data: { id: "i1", type_id: "workshop" } }).current.payload).toEqual({});
    expect(use({ isDraft: true }).current.payload).toEqual({});
    expect(state.keys).toEqual([]);
    expect(use({ data: { id: "i1", type_id: "task" } }).current.payload).toEqual({ checklist_template_id: "online" });
    expect(use({ isDraft: true, moveToIssue: true, data: { id: "d", type_id: "workshop" } }).current.payload).toEqual({
      checklist_template_id: "online",
    });
  });

  it("offers to load a list again that failed or takes long, and only while it is missing", () => {
    expect(use().current.retry).toBeUndefined();
    state.templates = undefined;
    const slow = use();
    expect(slow.current.retry).toBeUndefined();
    act(() => state.onLoadingSlow?.());
    expect(slow.current.retry).toBeTypeOf("function");
    state.error = new Error("Bad gateway");
    use().current.retry?.();
    expect(state.mutate).toHaveBeenCalledTimes(1);
    state.templates = { results: [short] };
    expect(use().current.retry).toBeUndefined();
  });

  it("sends nothing beside copied sub-work items", () => {
    expect(use({ isReplacedByCopy: true }).current.payload).toEqual({});
  });

  it("goes back to the default when the chosen template is gone", () => {
    const hook = use();
    act(() => hook.current.setValue("short"));
    act(() => hook.current.resetIfGone({ name: ["No"] }));
    expect(hook.current.value).toBe("short");
    act(() => hook.current.resetIfGone({ checklist_template_id: ["Gone"] }));
    expect(hook.current.value).toBe("online");
    expect(state.mutate).toHaveBeenCalled();
  });
});

describe("WorkshopChecklistField", () => {
  const show = (changes: object = {}) =>
    render(
      <WorkshopChecklistField
        workspaceSlug="acme"
        templates={[short, online] as never}
        value="online"
        onChange={vi.fn()}
        {...changes}
      />
    );
  const field = () => screen.getByRole("combobox", { hidden: true }) as HTMLButtonElement;

  it("lists the default first, named as such, then the others and none", async () => {
    show();
    expect(field().textContent).toContain('checklist_default {"name":"Online"}');
    fireEvent.click(field());
    expect((await screen.findAllByRole("option")).map((option) => option.textContent)).toEqual([
      'workshop_planner.create.checklist_default {"name":"Online"}',
      "Short",
      "workshop_planner.create.checklist_none",
    ]);
  });

  // Both zones, so that a date read or shown in the machine's zone fails wherever the tests run.
  it.each(["America/Los_Angeles", "Pacific/Auckland"])("dates the tasks in the project's zone from %s", (zone) => {
    vi.stubEnv("TZ", zone);
    expect(new Intl.DateTimeFormat().resolvedOptions().timeZone).toBe(zone);
    vi.useFakeTimers({ now: new Date("2027-01-01T12:00:00Z"), toFake: ["Date"] });
    // 23:30 UTC is already the next day in Warsaw. "After" counts from the last day, the 3rd.
    show({ time: { startsAt: "2027-03-01T23:30:00Z", endsAt: "2027-03-03T07:00:00Z" }, timeZone: "Europe/Warsaw" });
    const toggle = screen.getByRole("button", { name: "workshop_checklist.show_tasks" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    const rows = screen.getAllByRole("listitem").map((row) => row.textContent);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toMatch(/^Room.*when_before {"count":30} · .*Jan.*31.*2027.* · Anna$/);
    expect(rows[1]).toMatch(/^Stream.*Mar.*1.*2027.* · workshop_checklist.role {"name":"Streaming"}$/);
    expect(rows[2]).toMatch(/^Report.*Mar.*5.*2027.* · workshop_planner.templates.assignee_mode.workshop_trainer$/);
    expect(screen.queryByText("workshop_planner.checklist_dates.later")).toBeNull();
  });

  it("says nothing about dates where no session has to be added", () => {
    show({ isDatedLater: false });
    fireEvent.click(screen.getByRole("button", { name: "workshop_checklist.show_tasks" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    expect(screen.queryByText("workshop_planner.checklist_dates.later")).toBeNull();
  });

  it("says that the default applies while the list is missing, and tries again", () => {
    const onRetry = vi.fn();
    show({ templates: [], value: null, onRetry });
    expect(screen.getByRole("status").textContent).toContain("workshop_checklist.not_loaded");
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.retry" }));
    expect(onRetry).toHaveBeenCalled();
    cleanup();
    expect(show({ templates: [], value: null, onRetry, isReplacedByCopy: true }).container.innerHTML).toBe("");
  });

  it("says which tasks are due today because their day has passed", () => {
    vi.useFakeTimers({ now: new Date("2027-02-20T12:00:00Z"), toFake: ["Date"] });
    show({ time: { startsAt: "2027-03-02T08:00:00Z", endsAt: "2027-03-02T12:00:00Z" }, timeZone: "Europe/Warsaw" });
    fireEvent.click(screen.getByRole("button", { name: "workshop_checklist.show_tasks" }));
    const rows = screen.getAllByRole("listitem").map((row) => row.textContent);
    expect(rows[0]).toMatch(/^Room.* · workshop_checklist.due_today · Anna$/);
    expect(rows[1]).toMatch(/^Stream.*Mar.*1.*2027/);
  });

  it("leaves the dates out for a time zone the browser does not know", () => {
    show({ time: { startsAt: "2027-03-02T08:00:00Z", endsAt: "2027-03-02T12:00:00Z" }, timeZone: "Mars/Olympus" });
    fireEvent.click(screen.getByRole("button", { name: "workshop_checklist.show_tasks" }));
    expect(screen.getAllByRole("listitem")[0].textContent).toMatch(/when_before {"count":30} · Anna$/);
  });

  it("says when the dates come if no session is known", () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "workshop_checklist.show_tasks" }));
    expect(screen.getByText("workshop_planner.checklist_dates.later")).toBeTruthy();
  });

  it("is switched off, with the reason, beside copied sub-work items", () => {
    show({ isReplacedByCopy: true });
    expect(
      field().disabled || field().getAttribute("aria-disabled") === "true" || field().hasAttribute("data-disabled")
    ).toBe(true);
    expect(screen.getByText("workshop_checklist.replaced_by_copy")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /show_tasks/ })).toBeNull();
  });

  it("is absent in a workspace without templates", () => {
    expect(show({ templates: [], value: null }).container.innerHTML).toBe("");
  });
});
