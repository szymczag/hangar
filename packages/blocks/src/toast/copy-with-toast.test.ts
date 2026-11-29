/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

const { setToast } = vi.hoisted(() => ({ setToast: vi.fn((_props: unknown) => "toast-1") }));

vi.mock("./toast-manager", () => ({ setToast }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

import { copyWithToast } from "./copy-with-toast";

// Every copy in the apps reports its outcome through copyWithToast: "copied" only after the copy
// resolved, an error toast when it rejected, and no rejection left for the caller to drop.
describe("copyWithToast", () => {
  beforeEach(() => {
    setToast.mockClear();
  });

  it("shows the success toast only after the copy resolved", async () => {
    let resolveCopy: () => void = () => {};
    const copy = () =>
      new Promise<void>((resolve) => {
        resolveCopy = resolve;
      });

    const result = copyWithToast(copy, { title: "Copied", message: "Link copied" }, { title: "Failed" });
    expect(setToast).not.toHaveBeenCalled();

    resolveCopy();
    await expect(result).resolves.toBe(true);
    expect(setToast).toHaveBeenCalledTimes(1);
    expect(setToast).toHaveBeenCalledWith({ type: "success", title: "Copied", message: "Link copied" });
  });

  it("keeps an info success toast", async () => {
    await copyWithToast(async () => {}, { type: "info", title: "Copied" }, { title: "Failed" });
    expect(setToast).toHaveBeenCalledWith({ type: "info", title: "Copied", message: undefined });
  });

  it("shows the error toast, not the success one, and resolves false when the copy rejects", async () => {
    const result = copyWithToast(
      async () => Promise.reject(new Error("refused")),
      { title: "Copied" },
      { title: "Failed", message: "Try again" }
    );

    await expect(result).resolves.toBe(false);
    expect(setToast).toHaveBeenCalledTimes(1);
    expect(setToast).toHaveBeenCalledWith({ type: "error", title: "Failed", message: "Try again" });
  });

  it("treats a copy callback that throws synchronously as a failed copy", async () => {
    const result = copyWithToast(
      () => {
        throw new TypeError("Invalid URL");
      },
      { title: "Copied" },
      { title: "Failed" }
    );

    await expect(result).resolves.toBe(false);
    expect(setToast).toHaveBeenCalledWith({ type: "error", title: "Failed", message: undefined });
  });
});
