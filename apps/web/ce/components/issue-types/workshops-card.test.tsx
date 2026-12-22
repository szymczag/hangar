// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WorkshopsCard } from "./workshops-card";

const state = vi.hoisted(() => ({
  enabled: true,
  data: undefined as undefined | { enabled: boolean; workshop_count: number },
  mutate: vi.fn(),
  setProjectWorkshops: vi.fn(),
  toast: vi.fn(),
}));
vi.mock("swr", () => ({ default: (key: unknown) => ({ data: key ? state.data : undefined, mutate: state.mutate }) }));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: state.enabled } }),
}));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    getProjectWorkshops = vi.fn();
    setProjectWorkshops = state.setProjectWorkshops;
  },
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: state.toast }));
// English strings, so the assertions read as the page does.
vi.mock("@plane/i18n", async () => {
  const { englishT } = await import("@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/english.testing");
  return { useTranslation: () => ({ t: englishT }) };
});

const card = (isAdmin: boolean, onChanged = vi.fn()) =>
  render(<WorkshopsCard workspaceSlug="acme" projectId="p1" isAdmin={isAdmin} onChanged={onChanged} />);

beforeEach(() => {
  state.enabled = true;
  state.data = { enabled: false, workshop_count: 0 };
  state.mutate.mockReset();
  state.setProjectWorkshops.mockReset();
  state.toast.mockReset();
});
afterEach(cleanup);

describe("workshops card", () => {
  it("renders nothing while the capacity feature is off", () => {
    state.enabled = false;
    const { container } = card(true);
    expect(container.textContent).toBe("");
  });

  it("tells a member why there is no button", () => {
    card(false);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("Only project administrators can turn Workshops on or off.")).toBeTruthy();
  });

  it("lets an administrator enable Workshops", async () => {
    const onChanged = vi.fn();
    state.setProjectWorkshops.mockResolvedValue({ enabled: true, workshop_count: 0 });
    card(true, onChanged);
    expect(screen.queryByText("Only project administrators can turn Workshops on or off.")).toBeNull();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Enable Workshops" }));
    });
    expect(state.setProjectWorkshops).toHaveBeenCalledWith("acme", "p1", true);
    expect(onChanged).toHaveBeenCalled();
  });

  it("does not let Workshops be turned off while the project holds some", () => {
    state.data = { enabled: true, workshop_count: 1 };
    card(true);
    expect((screen.getByRole("button", { name: "Turn off" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/holds 1 Workshop,/)).toBeTruthy();
  });

  it("shows the server's reason when the change is refused", async () => {
    state.setProjectWorkshops.mockRejectedValue({ error: "Only administrators may change this." });
    card(true);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Enable Workshops" }));
    });
    expect(state.toast).toHaveBeenCalledWith(
      expect.objectContaining({ type: "error", message: "Only administrators may change this." })
    );
  });
});
