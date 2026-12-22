// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
// English strings, so the assertions read as the page does.
vi.mock("@plane/i18n", async () => {
  const { englishT } = await import("../shared/english.testing");
  return { useTranslation: () => ({ t: englishT }) };
});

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
// While the list is open the page behind it is inert, so the trigger is looked up hidden too.
const trigger = () => screen.getByRole("combobox", { name: "Workshop (optional while searching)", hidden: true });
const open = async () => {
  fireEvent.click(trigger());
  await screen.findByRole("listbox");
};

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

  it("does not search until it is opened, then searches what is typed", async () => {
    picker();
    expect(state.keys.at(-1)).toBeNull();
    await open();
    fireEvent.change(screen.getByRole("combobox", { name: "Search Workshop work items" }), {
      target: { value: "TRN-14" },
    });
    expect(state.keys.at(-1)).toEqual(["capacity-workshops", "acme", "TRN-14"]);
  });

  it("offers the results as options of a listbox and picks one", async () => {
    state.swr = { data: { results: [issue] } };
    const onChange = picker();
    await open();
    expect(trigger().getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(screen.getByRole("option", { name: "TRN-14 · NetSec workshop" }));
    expect(onChange).toHaveBeenCalledWith(issue);
  });

  it("closes on Escape and leaves the choice alone", async () => {
    state.swr = { data: { results: [issue] } };
    const onChange = picker();
    await open();
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Search Workshop work items" }), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
    expect(trigger().getAttribute("aria-expanded")).toBe("false");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("closes on a press outside it", async () => {
    state.swr = { data: { results: [issue] } };
    picker();
    await open();
    await act(async () => {
      fireEvent.pointerDown(document.body);
      fireEvent.mouseDown(document.body);
      fireEvent.click(document.body);
    });
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
  });

  it("plans without a work item from the list", async () => {
    state.swr = { data: { results: [issue] } };
    const onChange = picker(issue);
    await open();
    fireEvent.click(screen.getByRole("button", { name: /Plan without a work item/ }));
    expect(onChange).toHaveBeenCalledWith(null);
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
  });

  it("shows a failed search as an error with retry, not as no matches", async () => {
    state.swr = { error: new Error("boom") };
    picker();
    await open();
    expect(screen.getByRole("alert").textContent).toContain("Workshop work items could not be loaded.");
    expect(screen.queryByText(/No Workshop work item/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.mutate).toHaveBeenCalled();
  });

  it("says when nothing matches", async () => {
    state.swr = { data: { results: [] } };
    picker();
    await open();
    expect(screen.getByText(/No Workshop work items you can see/)).toBeTruthy();
  });

  it("names the chosen work item and detaches it", () => {
    const onChange = picker(issue);
    expect(trigger().textContent).toContain("TRN-14 · NetSec workshop");
    fireEvent.click(screen.getByRole("button", { name: "Detach the work item" }));
    expect(onChange).toHaveBeenCalledWith(null);
  });
});
