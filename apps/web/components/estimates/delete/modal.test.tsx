/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { initPromise, setLanguage } from "@plane/i18n";
import { DeleteEstimateModal } from "./modal";

const state = vi.hoisted(() => ({
  isEnabled: false,
  deleteEstimate: vi.fn(),
  updateProject: vi.fn(),
  handleClose: vi.fn(),
  toast: vi.fn(),
}));

vi.mock("@/hooks/store/estimates", () => ({
  useProjectEstimates: () => ({
    areEstimateEnabledByProjectId: () => state.isEnabled,
    deleteEstimate: state.deleteEstimate,
  }),
}));
vi.mock("@/hooks/store/estimates/use-estimate", () => ({ useEstimate: () => ({ asJson: { name: "Points" } }) }));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ updateProject: state.updateProject }) }));
vi.mock("@plane/blocks/toast", () => ({ setToast: state.toast }));

beforeAll(() => initPromise);
beforeEach(() => {
  vi.resetAllMocks();
  state.isEnabled = false;
});
afterEach(cleanup);
afterAll(() => setLanguage("en"));

describe.each([
  {
    language: "en",
    button: "Delete Estimate",
    success: { title: "Estimate deleted", message: "Estimate has been removed from your project." },
    error: {
      title: "Estimate deletion failed",
      message: "We were unable to delete the estimate, please try again.",
    },
    disableError: { title: "Error!", message: "Estimate could not be disabled. Please try again" },
  },
  {
    language: "pl",
    button: "Usuń system szacowania",
    success: { title: "Usunięto system szacowania", message: "System szacowania został usunięty z projektu." },
    error: {
      title: "Nie udało się usunąć systemu szacowania",
      message: "Nie udało się usunąć systemu szacowania. Spróbuj ponownie.",
    },
    disableError: { title: "Błąd", message: "Nie udało się wyłączyć szacowania. Spróbuj ponownie." },
  },
] as const)("deleting an estimate in $language", ({ language, button, success, error, disableError }) => {
  beforeAll(() => setLanguage(language));

  const confirmDeletion = () => {
    render(
      <DeleteEstimateModal workspaceSlug="acme" projectId="p" estimateId="e" isOpen handleClose={state.handleClose} />
    );
    fireEvent.click(screen.getByRole("button", { name: button }));
  };

  it("says that the estimate is gone and closes", async () => {
    state.deleteEstimate.mockResolvedValue(undefined);
    confirmDeletion();
    await waitFor(() => expect(state.toast).toHaveBeenCalledWith({ type: "success", ...success }));
    expect(state.handleClose).toHaveBeenCalledOnce();
  });

  it("says that the deletion failed and stays open", async () => {
    state.deleteEstimate.mockRejectedValue(new Error("500"));
    confirmDeletion();
    await waitFor(() => expect(state.toast).toHaveBeenCalledWith({ type: "error", ...error }));
    expect(state.handleClose).not.toHaveBeenCalled();
    expect(state.updateProject).not.toHaveBeenCalled();
  });

  it("turns estimates off in a project that used the estimate", async () => {
    state.isEnabled = true;
    confirmDeletion();
    await waitFor(() => expect(state.handleClose).toHaveBeenCalledOnce());
    expect(state.updateProject).toHaveBeenCalledWith("acme", "p", { estimate: null });
    expect(state.toast.mock.calls).toEqual([[{ type: "success", ...success }]]);
  });

  it("does not call the deletion failed when only turning estimates off did", async () => {
    state.isEnabled = true;
    state.updateProject.mockRejectedValue(new Error("500"));
    confirmDeletion();
    await waitFor(() => expect(state.handleClose).toHaveBeenCalledOnce());
    expect(state.toast.mock.calls).toEqual([[{ type: "success", ...success }], [{ type: "error", ...disableError }]]);
  });
});
