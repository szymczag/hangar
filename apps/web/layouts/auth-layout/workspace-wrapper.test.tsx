// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The workspace shows the spinner only until the member information is first
 * known. Coming back online (the browser's `online` event) makes the data
 * library fetch that information again, and the store reports it as loading
 * meanwhile; the open screen must stay mounted through that. It used to be
 * replaced by the spinner, which unmounted an open page: after a server limit
 * close its live connection was created again, and its limit banner was gone
 * until live closed the document again (FORK.md row 252).
 */

import { act, cleanup, render } from "@testing-library/react";
import { useSyncExternalStore } from "react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The permissions store as the wrapper reads it: `loader` is set while the
// member information is fetched, and the wrapper re-renders when it changes.
const permissions = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  const store = {
    version: 0,
    loader: false,
    workspaceInfo: undefined as Record<string, unknown> | undefined,
    pending: [] as (() => void)[],
    fetches: 0,
    update(patch: { loader?: boolean; workspaceInfo?: Record<string, unknown> }) {
      Object.assign(store, patch);
      store.version += 1;
      listeners.forEach((listener) => listener());
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    // As base-permissions.store: loading until the response arrives.
    fetchUserWorkspaceInfo: async () => {
      store.fetches += 1;
      store.update({ loader: true });
      await new Promise<void>((resolve) => store.pending.push(resolve));
      store.update({ loader: false, workspaceInfo: { role: 15 } });
      return store.workspaceInfo;
    },
  };
  return store;
});

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme" }) }));
// Only the spinner and the children matter here; the other screens' components are stubs.
vi.mock("@makeplane/propel/icons", () => ({ LogOutOutline: () => null }));
vi.mock("@makeplane/propel/components/button", () => ({ Button: () => null }));
vi.mock("@makeplane/propel/components/tooltip", () => ({ Tooltip: () => null }));
vi.mock("@plane/blocks/empty-state", () => ({ EmptyStateDetailed: () => null }));
vi.mock("@plane/blocks/icons", () => ({ HangarLogo: () => null }));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@/components/common/logo-spinner", () => ({ LogoSpinner: () => <div data-testid="spinner" /> }));
vi.mock("@/hooks/store/use-favorite", () => ({ useFavorite: () => ({ fetchFavorite: async () => undefined }) }));
vi.mock("@/hooks/store/use-member", () => ({
  useMember: () => ({ workspace: { fetchWorkspaceMembers: async () => undefined } }),
}));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ fetchPartialProjects: async () => undefined }) }));
vi.mock("@/hooks/store/use-project-state", () => ({
  useProjectState: () => ({ fetchWorkspaceStates: async () => undefined }),
}));
vi.mock("@/hooks/store/use-workspace", () => ({
  useWorkspace: () => ({
    workspaces: { "workspace-1": { id: "workspace-1", slug: "acme" } },
    fetchSidebarNavigationPreferences: async () => undefined,
    fetchProjectNavigationPreferences: async () => undefined,
  }),
}));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ signOut: async () => undefined, data: { email: "member@example.com" } }),
  useUserPermissions: () => {
    useSyncExternalStore(permissions.subscribe, () => permissions.version);
    return {
      loader: permissions.loader,
      workspaceInfoBySlug: () => permissions.workspaceInfo,
      fetchUserWorkspaceInfo: permissions.fetchUserWorkspaceInfo,
      fetchUserProjectPermissions: async () => undefined,
      allowPermissions: () => true,
    };
  },
}));
vi.mock("@/hooks/use-platform-os", () => ({ usePlatformOS: () => ({ isMobile: false }) }));

import { WorkspaceAuthWrapper } from "./workspace-wrapper";

const page = () => (
  // A fresh cache per test, with the application's revalidation defaults.
  <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0, revalidateOnFocus: true }}>
    <WorkspaceAuthWrapper>
      <div data-testid="content" />
    </WorkspaceAuthWrapper>
  </SWRConfig>
);

// The data library revalidates on a timer after the window event.
const dispatch = async (type: string) => {
  await act(async () => {
    window.dispatchEvent(new Event(type));
    await new Promise((resolve) => setTimeout(resolve, 5));
  });
};

const respond = async () => {
  await act(async () => {
    permissions.pending.splice(0).forEach((resolve) => resolve());
    // The data library ends its deduplication window on a timer.
    await new Promise((resolve) => setTimeout(resolve, 5));
  });
};

describe("WorkspaceAuthWrapper", () => {
  beforeEach(() => {
    permissions.update({ loader: false, workspaceInfo: undefined });
    permissions.pending = [];
    permissions.fetches = 0;
  });
  afterEach(cleanup);

  it("shows the spinner while the member information first loads", async () => {
    const view = render(page());
    await act(async () => {});

    expect(permissions.fetches).toBe(1);
    expect(view.queryByTestId("spinner")).not.toBeNull();
    expect(view.queryByTestId("content")).toBeNull();

    await respond();
    expect(view.queryByTestId("content")).not.toBeNull();
  });

  it("keeps the open screen mounted while coming back online fetches the member information again", async () => {
    const view = render(page());
    await act(async () => {});
    await respond();
    const content = view.getByTestId("content");

    await dispatch("online");

    // The refetch is running: the store reports it as loading.
    expect(permissions.fetches).toBe(2);
    expect(permissions.loader).toBe(true);
    expect(view.queryByTestId("spinner")).toBeNull();
    // The same element: the screen was not unmounted and mounted again.
    expect(view.getByTestId("content")).toBe(content);

    await respond();
    expect(view.getByTestId("content")).toBe(content);
  });

  it("does not fetch the member information again on focus", async () => {
    render(page());
    await act(async () => {});
    await respond();

    await dispatch("focus");

    expect(permissions.fetches).toBe(1);
  });
});
