/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { deferModule, DeferredModuleError, hasFailedInPlace, useDeferredModule } from ".";
import type { TDeferredModule } from ".";

type TWidgetModule = { Widget: () => React.ReactNode };
const widgetModule: TWidgetModule = { Widget: () => <p>widget</p> };

function Host({ deferred }: { deferred: TDeferredModule<TWidgetModule> }) {
  const { module, hasFailed } = useDeferredModule(deferred);
  if (hasFailed) return <DeferredModuleError />;
  return module ? <module.Widget /> : <p>loading</p>;
}

afterEach(() => vi.restoreAllMocks());

describe("useDeferredModule", () => {
  it("shows the fallback, then the module, and imports it once for two places", async () => {
    const importModule = vi.fn(async () => widgetModule);
    const deferred = deferModule(importModule);
    render(
      <>
        <Host deferred={deferred} />
        <Host deferred={deferred} />
      </>
    );
    expect(screen.getAllByText("loading")).toHaveLength(2);
    expect(await screen.findAllByText("widget")).toHaveLength(2);
    expect(importModule).toHaveBeenCalledTimes(1);
  });

  it("renders a module that was loaded ahead without the fallback", async () => {
    const deferred = deferModule(async () => widgetModule);
    await deferred.load();
    render(<Host deferred={deferred} />);
    expect(screen.queryByText("loading")).toBeNull();
    screen.getByText("widget");
  });

  it("reports a failed load in place", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const deferred = deferModule<TWidgetModule>(async () => {
      throw new Error("Failed to fetch dynamically imported module");
    });
    render(<Host deferred={deferred} />);
    expect((await screen.findByRole("alert")).textContent).toContain("could not be loaded");
    expect(await screen.findByRole("button", { name: "Refresh" })).toBeTruthy();
    expect(screen.queryByText("loading")).toBeNull();
  });
});

describe("hasFailedInPlace", () => {
  it("knows the failure of a deferred module from any other", async () => {
    const gone = new Error("gone");
    const deferred = deferModule<TWidgetModule>(() => Promise.reject(gone));
    await expect(deferred.load()).rejects.toBe(gone);
    expect(hasFailedInPlace(gone)).toBe(true);
    expect(hasFailedInPlace(new Error("gone"))).toBe(false);
  });
});
