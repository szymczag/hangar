// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { WorkshopChecklistField } from "@/components/workshops/checklist-field";
import CapacityImportsPage from "./page";

/** The one checklist choice for all selected trainings goes out with the import. */

const mocks = vi.hoisted(() => ({
  field: undefined as unknown,
  importTrainings: vi.fn(),
  setToast: vi.fn(),
}));
const training = {
  id: "event",
  title: "NetSec",
  rule_label: "Training",
  trainer_id: "anna",
  display_name: "Anna",
  status: "confirmed",
  starts_at: "2027-03-01T08:00:00Z",
  minutes: 420,
};
const templates = [
  { id: "onsite", name: "On-site", is_default: true, items: [] },
  { id: "online", name: "Online", is_default: false, items: [] },
];

vi.mock("swr", () => ({
  default: (key: unknown) => ({
    data: { results: Array.isArray(key) ? [training] : templates },
    mutate: () => Promise.resolve(),
  }),
}));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    importTrainings = mocks.importTrainings;
  },
}));
vi.mock("@/components/workshops/checklist-field", () => ({
  WorkshopChecklistField: (props: unknown) => {
    mocks.field = props;
    return null;
  },
}));
vi.mock("@makeplane/propel/components/select-field", () => ({
  SelectField: ({ onValueChange }: { onValueChange: (value: string) => void }) => (
    <button type="button" onClick={() => onValueChange("project")}>
      project
    </button>
  ),
}));
vi.mock("@/components/auth-screens/not-authorized-view", () => ({ NotAuthorizedView: () => null }));
vi.mock("@/components/core/page-title", () => ({ PageHead: () => null }));
vi.mock("../shared/month-stepper", () => ({ MonthStepper: () => null }));
vi.mock("../shared/viewer-timezone", () => ({ useViewerTimezone: () => "Europe/Warsaw" }));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: true } }),
}));
vi.mock("@/hooks/store/use-project", () => ({
  useProject: () => ({ joinedProjectIds: ["project"], getProjectById: () => ({ name: "Training" }) }),
}));
vi.mock("@/hooks/store/user", () => ({ useUserPermissions: () => ({ allowPermissions: () => true }) }));
vi.mock("@/plane-web/hooks/use-issue-types", () => ({ useIssueTypes: vi.fn() }));
vi.mock("@plane/blocks/toast", () => ({ setToast: mocks.setToast }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) => (values ? `${key} ${JSON.stringify(values)}` : key),
    currentLocale: "en",
  }),
}));

const field = () => mocks.field as Parameters<typeof WorkshopChecklistField>[0];
const runImport = async () => {
  fireEvent.click(screen.getByRole("checkbox"));
  await act(async () => void fireEvent.click(screen.getByRole("button", { name: /imports.import_count/ })));
};

beforeEach(() => {
  mocks.importTrainings.mockResolvedValue({
    created: [{ id: "new", checklist: { created: 2, skipped_assignees: [], failed: false } }],
    skipped: [],
  });
  const Page = CapacityImportsPage as unknown as React.ComponentType<{ params: { workspaceSlug: string } }>;
  render(
    <MemoryRouter>
      <Page params={{ workspaceSlug: "acme" }} />
    </MemoryRouter>
  );
  fireEvent.click(screen.getByRole("button", { name: "project" }));
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("importing trainings", () => {
  it.each([
    ["online", "online"],
    [null, null],
    [undefined, "onsite"],
  ])("sends the choice %j as %j and says how many tasks were added", async (choice, sent) => {
    if (choice !== undefined) act(() => field().onChange(choice));
    await runImport();
    expect(mocks.importTrainings).toHaveBeenCalledWith("acme", "project", ["event"], { checklist_template_id: sent });
    expect(mocks.setToast).toHaveBeenCalledWith(
      expect.objectContaining({ type: "success", message: 'workshop_checklist.added {"count":2}' })
    );
  });

  it("goes back to the default when the chosen template is gone", async () => {
    mocks.importTrainings.mockRejectedValue({ code: "checklist_template_not_found" });
    act(() => field().onChange("online"));
    await runImport();
    expect(mocks.setToast).toHaveBeenCalledWith(
      expect.objectContaining({ type: "error", message: "workshop_checklist.gone" })
    );
    expect(field().value).toBe("onsite");
  });

  it("does not announce dates for a session to come: each training has its own", () => {
    expect(field().isDatedLater).toBe(false);
  });
});
