// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The router shim keeps its identity across renders that change nothing it
 * uses (FORK.md row 230). React Router hands out a new params object each
 * time the route tree renders, which since 8.5 is every location change; the
 * shim, and every effect listing it as a dependency, used to follow that
 * identity and run again.
 */

import type { ReactNode } from "react";
import { cleanup, renderHook } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { useRouter } from "./navigation";
import { RoutePolicyProvider, useStableRouteParams } from "./route-policy-context";

afterEach(() => cleanup());

describe("useStableRouteParams", () => {
  it("returns the same object while the values are equal", () => {
    const { result, rerender } = renderHook(({ params }) => useStableRouteParams(params), {
      initialProps: { params: { workspaceSlug: "hangar-vr", projectId: "p1" } as Record<string, string | undefined> },
    });
    const first = result.current;
    rerender({ params: { workspaceSlug: "hangar-vr", projectId: "p1" } });
    expect(result.current).toBe(first);
    rerender({ params: { workspaceSlug: "hangar-vr", projectId: "p1", workItem: undefined } });
    expect(result.current).toBe(first);
    rerender({ params: { workspaceSlug: "hangar-vr", projectId: "p2" } });
    expect(result.current).not.toBe(first);
    expect(result.current).toEqual({ workspaceSlug: "hangar-vr", projectId: "p2" });
  });
});

describe("useRouter", () => {
  const props: { params: Record<string, string | undefined>; defaultWorkspaceSlug?: string } = { params: {} };
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <MemoryRouter initialEntries={["/"]}>
        <RoutePolicyProvider params={props.params} defaultWorkspaceSlug={props.defaultWorkspaceSlug}>
          {children}
        </RoutePolicyProvider>
      </MemoryRouter>
    );
  }

  it("keeps its identity when the route tree re-renders with equal params", () => {
    props.params = { workspaceSlug: "hangar-vr" };
    props.defaultWorkspaceSlug = "hangar-vr";
    const { result, rerender } = renderHook(() => useRouter(), { wrapper: Wrapper });
    const first = result.current;
    for (let i = 0; i < 5; i++) {
      props.params = { workspaceSlug: "hangar-vr" };
      rerender();
    }
    expect(result.current).toBe(first);
  });

  it("changes when the default workspace it normalises against changes", () => {
    props.params = {};
    props.defaultWorkspaceSlug = "hangar-vr";
    const { result, rerender } = renderHook(() => useRouter(), { wrapper: Wrapper });
    const first = result.current;
    props.defaultWorkspaceSlug = "other";
    rerender();
    expect(result.current).not.toBe(first);
  });
});
