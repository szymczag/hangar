/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useResetLink } from "./use-reset-link";

// The unit suites run without a DOM, so effects never run on their own. This
// file runs mount effects during the render instead, which is when React runs
// them in a browser: after the first render, before any user action.
vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof import("react")>();
  return { ...react, useEffect: (effect: () => void) => void effect() };
});

const UID = "MDE5MmY0YTAtN2U0Ny03YzNhLWI2NzQtNTZmYjM5ZDBjNjA4";
const TOKEN = "cz1k2a-4b3c1f0e9d8c7b6a5f4e3d2c1b0a9f8e";
const SEARCH = `?uidb64=${UID}&token=${TOKEN}&email=ada%40example.com`;

const browser = (search: string) => {
  const replaceState = vi.fn();
  vi.stubGlobal("window", {
    history: { state: { idx: 0, key: "default", usr: null }, replaceState },
    location: { href: `https://hangar.test/accounts/reset-password/${search}` },
  });
  return replaceState;
};

const mount = (search: string) => {
  const seen: ReturnType<typeof useResetLink>[] = [];
  function Probe() {
    seen.push(useResetLink());
    return null;
  }
  const router = createMemoryRouter([{ path: "/accounts/reset-password", element: h(Probe) }], {
    initialEntries: [`/accounts/reset-password/${search}`],
  });
  renderToStaticMarkup(h(RouterProvider, { router }));
  return seen;
};

afterEach(() => vi.unstubAllGlobals());

describe("useResetLink", () => {
  it("keeps the link in memory and removes uid and token from the address on mount", () => {
    const replaceState = browser(SEARCH);

    const [link] = mount(SEARCH);

    expect(link).toEqual({ uidb64: UID, token: TOKEN, email: "ada@example.com" });
    expect(replaceState).toHaveBeenCalledTimes(1);
    // The router's state for the entry is kept, so Back and Forward still work.
    expect(replaceState).toHaveBeenCalledWith(
      { idx: 0, key: "default", usr: null },
      "",
      "/accounts/reset-password/?email=ada%40example.com"
    );
  });

  it("does not touch an address without a link", () => {
    const replaceState = browser("?error_code=5125");

    const [link] = mount("?error_code=5125");

    expect(link).toEqual({ uidb64: null, token: null, email: "" });
    expect(replaceState).not.toHaveBeenCalled();
  });
});
