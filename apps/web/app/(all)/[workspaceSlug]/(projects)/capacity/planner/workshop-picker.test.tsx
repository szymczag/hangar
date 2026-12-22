// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TPlanIssue } from "@/services/capacity.service";
import { WorkshopPicker, workshopLabel } from "./workshop-picker";
import { workItemPath, workshopIdentifier } from "./workshop-planner.utils";

const state = vi.hoisted(() => ({
  swr: {} as { data?: { results: unknown[] }; error?: unknown; isLoading?: boolean },
  mutate: vi.fn(),
  keys: [] as unknown[],
}));
vi.mock("swr", () => ({
  default: (key: unknown) => {
    state.keys.push(key);
    return { ...state.swr, mutate: state.mutate };
  },
}));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const issue: TPlanIssue = {
  id: "i1",
  name: "NetSec workshop",
  sequence_id: 14,
  project_id: "p1",
  project_identifier: "TRN",
};

const picker = (value: TPlanIssue | null = null) => {
  const onChange = vi.fn();
  render(<WorkshopPicker workspaceSlug="acme" value={value} onChange={onChange} />);
  return onChange;
};
const open = () => fireEvent.click(screen.getByRole("button", { name: /Choose a Workshop work item|TRN-14/ }));

beforeEach(() => {
  state.swr = {};
  state.mutate.mockReset();
  state.keys = [];
});
afterEach(cleanup);

describe("workshop picker", () => {
  it("names and links a work item by its identifier", () => {
    expect(workshopLabel(issue)).toBe("TRN-14 · NetSec workshop");
    expect(workshopIdentifier(issue)).toBe("TRN-14");
    expect(workItemPath("acme", issue)).toBe("/acme/browse/TRN-14/");
  });

  it("does not search until it is opened, then searches what is typed", () => {
    picker();
    expect(state.keys.at(-1)).toBeNull();
    open();
    fireEvent.change(screen.getByPlaceholderText("Search Workshop work items"), { target: { value: "TRN-14" } });
    expect(state.keys.at(-1)).toEqual(["capacity-workshops", "acme", "TRN-14"]);
  });

  it("offers the results and picks one", () => {
    state.swr = { data: { results: [issue] } };
    const onChange = picker();
    open();
    fireEvent.click(screen.getByRole("button", { name: "TRN-14 · NetSec workshop" }));
    expect(onChange).toHaveBeenCalledWith(issue);
  });

  it("shows a failed search as an error with retry, not as no matches", () => {
    state.swr = { error: new Error("boom") };
    picker();
    open();
    expect(screen.getByRole("alert").textContent).toContain("workshop_planner.picker.search_failed");
    expect(screen.queryByText(/No Workshop work item/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.retry" }));
    expect(state.mutate).toHaveBeenCalled();
  });

  it("says when nothing matches", () => {
    state.swr = { data: { results: [] } };
    picker();
    open();
    expect(screen.getByText(/No Workshop work items you can see/)).toBeTruthy();
  });

  it("detaches the chosen work item", () => {
    const onChange = picker(issue);
    fireEvent.click(screen.getByRole("button", { name: "Detach the work item" }));
    expect(onChange).toHaveBeenCalledWith(null);
  });
});
