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
 *
 * When that refetch finds the user is no longer a member (the API answers
 * with an empty membership, or refuses with 403 or 404), the screen is
 * replaced by the no-access state rather than kept with the earlier role; any
 * other failure keeps the screen (FORK.md row 253).
 */

import { act, cleanup, render } from "@testing-library/react";
import { useSyncExternalStore } from "react";
import { SWRConfig } from "swr";
import { WEB_SWR_CONFIG } from "@plane/constants";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The permissions store as the wrapper reads it: `loader` is set while the
// member information is fetched, and the wrapper re-renders when it changes.
const permissions = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  const store = {
    version: 0,
    // The real store, when a test uses it instead of this stand-in.
    real: null as null | Record<string, unknown>,
    loader: false,
    // Member information per workspace slug, and the role the next response carries.
    infoBySlug: {} as Record<string, { role: number }>,
    nextRole: 15,
    slug: "acme",
    pending: [] as (() => void)[],
    fetches: 0,
    update(patch: { loader?: boolean; infoBySlug?: Record<string, { role: number }>; slug?: string }) {
      Object.assign(store, patch);
      store.version += 1;
      listeners.forEach((listener) => listener());
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    // As base-permissions.store: loading until the response arrives.
    fetchUserWorkspaceInfo: async (slug: string) => {
      store.fetches += 1;
      store.update({ loader: true });
      await new Promise<void>((resolve) => store.pending.push(resolve));
      store.update({ loader: false, infoBySlug: { ...store.infoBySlug, [slug]: { role: store.nextRole } } });
      return store.infoBySlug[slug];
    },
  };
  return store;
});

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: permissions.slug }) }));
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
    workspaces: {
      "workspace-1": { id: "workspace-1", slug: "acme" },
      "workspace-2": { id: "workspace-2", slug: "beta" },
    },
    fetchSidebarNavigationPreferences: async () => undefined,
    fetchProjectNavigationPreferences: async () => undefined,
  }),
}));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ signOut: async () => undefined, data: { email: "member@example.com" } }),
  useUserPermissions: () => {
    useSyncExternalStore(permissions.subscribe, () => permissions.version);
    if (permissions.real) return permissions.real;
    return {
      loader: permissions.loader,
      workspaceInfoBySlug: (slug: string) => permissions.infoBySlug[slug],
      fetchUserWorkspaceInfo: permissions.fetchUserWorkspaceInfo,
      fetchUserProjectPermissions: async () => undefined,
      allowPermissions: () => true,
    };
  },
}));
// The member information and project roles requests behind the real store.
const workspaceMemberMe = vi.hoisted(() => vi.fn());
const getWorkspaceUserProjectsRole = vi.hoisted(() => vi.fn());
vi.mock("@/services/workspace.service", () => ({
  WorkspaceService: class {
    workspaceMemberMe = workspaceMemberMe;
    getWorkspaceUserProjectsRole = getWorkspaceUserProjectsRole;
  },
}));

// What the API answers for a user who is not an active member of the
// workspace: 200 with `WorkspaceMemberMeSerializer(None).data`, no `id`, `role` null.
const EMPTY_MEMBERSHIP = {
  deleted_at: null,
  role: null,
  company_role: "",
  view_props: null,
  default_props: null,
  issue_props: null,
  is_active: false,
  getting_started_checklist: null,
  tips: null,
  explored_features: null,
  created_by: null,
  updated_by: null,
  workspace: null,
  member: null,
};
vi.mock("@/services/project/project-member.service", () => ({ default: {} }));
vi.mock("@/services/user.service", () => ({ default: {} }));
vi.mock("@/hooks/use-platform-os", () => ({ usePlatformOS: () => ({ isMobile: false }) }));

import { reaction, toJS } from "mobx";
import { useUserPermissions } from "@/hooks/store/user";
import type { RootStore } from "@/store/root.store";
import { BaseUserPermissionStore } from "@/store/user/base-permissions.store";
import { WorkspaceAuthWrapper } from "./workspace-wrapper";

// Every render of the open screen, with the workspace and role it showed.
const renders: { slug: string; role: number | undefined }[] = [];

function Screen() {
  const { workspaceInfoBySlug } = useUserPermissions();
  const role = workspaceInfoBySlug(permissions.slug)?.role;
  renders.push({ slug: permissions.slug, role });
  return <div data-testid="content" data-role={role} />;
}

const page = (overrides: { errorRetryInterval?: number } = {}) => (
  // The application's SWR configuration, with a fresh cache per test and no
  // deduplication window, so a test can fetch again right after a response.
  <SWRConfig value={{ ...WEB_SWR_CONFIG, provider: () => new Map(), dedupingInterval: 0, ...overrides }}>
    <WorkspaceAuthWrapper>
      <Screen />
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
    permissions.real = null;
    permissions.update({ loader: false, infoBySlug: {}, slug: "acme" });
    permissions.nextRole = 15;
    permissions.pending = [];
    permissions.fetches = 0;
    renders.length = 0;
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

  it("shows a role changed by the refetch on the same screen", async () => {
    const view = render(page());
    await act(async () => {});
    await respond();
    const content = view.getByTestId("content");
    expect(content.dataset.role).toBe("15");

    permissions.nextRole = 5;
    await dispatch("online");
    await respond();

    expect(view.getByTestId("content")).toBe(content);
    expect(content.dataset.role).toBe("5");
  });

  it("shows the spinner, never the screen, for a workspace whose member information is loading", async () => {
    const view = render(page());
    await act(async () => {});
    await respond();
    expect(view.queryByTestId("content")).not.toBeNull();

    await act(async () => {
      permissions.update({ slug: "beta" });
      await new Promise((resolve) => setTimeout(resolve, 5));
    });

    expect(permissions.loader).toBe(true);
    expect(view.queryByTestId("spinner")).not.toBeNull();
    expect(view.queryByTestId("content")).toBeNull();
    expect(renders.filter((entry) => entry.slug === "beta")).toEqual([]);

    await respond();
    expect(view.getByTestId("content").dataset.role).toBe("15");
  });

  describe("with the permissions store", () => {
    let dispose: (() => void) | undefined;

    // The real store; the wrapper re-renders when its loader or member information changes.
    const withRealStore = () => {
      const store = new BaseUserPermissionStore({ router: { workspaceSlug: "acme" } } as unknown as RootStore);
      dispose = reaction(
        () => [store.loader, JSON.stringify(toJS(store.workspaceUserInfo))],
        () => permissions.update({})
      );
      permissions.real = store as unknown as Record<string, unknown>;
      return store;
    };

    beforeEach(() => {
      workspaceMemberMe.mockReset();
      workspaceMemberMe.mockResolvedValue({ id: "member-1", role: 15 });
      getWorkspaceUserProjectsRole.mockReset();
      getWorkspaceUserProjectsRole.mockResolvedValue({ "project-1": 15 });
      vi.spyOn(console, "error").mockImplementation(() => undefined);
    });
    afterEach(() => dispose?.());

    it("replaces the open screen with the no-access state when coming back online finds the membership removed", async () => {
      const store = withRealStore();
      const view = render(page({ errorRetryInterval: 10 }));
      await act(async () => {});
      expect(view.getByTestId("content").dataset.role).toBe("15");
      expect(store.getProjectRoleByWorkspaceSlugAndProjectId("acme", "project-1")).toBe(15);

      // The user was removed: the member information is an empty membership, and
      // the project roles request is refused (the service rejects with the response).
      workspaceMemberMe.mockResolvedValue(EMPTY_MEMBERSHIP);
      getWorkspaceUserProjectsRole.mockRejectedValue({ status: 403, data: { detail: "refused" } });
      await dispatch("online");
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 200));
      });

      expect(workspaceMemberMe).toHaveBeenCalledTimes(2);
      expect(store.loader).toBe(false);
      expect(store.workspaceInfoBySlug("acme")).toBeUndefined();
      expect(store.getProjectRoleByWorkspaceSlugAndProjectId("acme", "project-1")).toBeUndefined();
      expect(view.queryByTestId("content")).toBeNull();
      expect(view.queryByTestId("spinner")).toBeNull();
      expect(view.queryByText("Not Authorized!")).not.toBeNull();
    });

    it("shows the no-access state, never the screen, when the first load finds no membership", async () => {
      workspaceMemberMe.mockResolvedValue(EMPTY_MEMBERSHIP);
      const store = withRealStore();
      const view = render(page({ errorRetryInterval: 10 }));
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 200));
      });

      expect(workspaceMemberMe).toHaveBeenCalledTimes(1);
      expect(store.loader).toBe(false);
      expect(store.workspaceUserInfo).toEqual({});
      expect(view.queryByTestId("spinner")).toBeNull();
      expect(view.queryByText("Not Authorized!")).not.toBeNull();
      expect(renders).toEqual([]);
    });

    it("replaces the open screen with the no-access state when coming back online is refused with a 403", async () => {
      const store = withRealStore();
      // A short retry interval, so a retry would run within the test.
      const view = render(page({ errorRetryInterval: 10 }));
      await act(async () => {});
      expect(view.getByTestId("content").dataset.role).toBe("15");

      workspaceMemberMe.mockRejectedValue({ status: 403 });
      await dispatch("online");

      expect(workspaceMemberMe).toHaveBeenCalledTimes(2);
      expect(store.loader).toBe(false);
      expect(view.queryByTestId("content")).toBeNull();
      expect(view.queryByTestId("spinner")).toBeNull();
      expect(view.queryByText("Not Authorized!")).not.toBeNull();

      // The refusal is not retried, so the spinner does not come back over it.
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 200));
      });
      expect(workspaceMemberMe).toHaveBeenCalledTimes(2);
      expect(view.queryByTestId("spinner")).toBeNull();
      expect(view.queryByText("Not Authorized!")).not.toBeNull();
    });

    it("keeps the open screen and its role when coming back online fails with a 500", async () => {
      const store = withRealStore();
      const view = render(page());
      await act(async () => {});
      const content = view.getByTestId("content");

      workspaceMemberMe.mockRejectedValueOnce({ status: 500 });
      await dispatch("online");

      expect(workspaceMemberMe).toHaveBeenCalledTimes(2);
      expect(store.loader).toBe(false);
      expect(view.getByTestId("content")).toBe(content);
      expect(content.dataset.role).toBe("15");
      expect(view.queryByText("Not Authorized!")).toBeNull();
    });

    it("does not retry a refused project roles request", async () => {
      withRealStore();
      const view = render(page({ errorRetryInterval: 10 }));
      await act(async () => {});
      expect(getWorkspaceUserProjectsRole).toHaveBeenCalledTimes(1);

      // The user was removed: the next project roles request is refused.
      workspaceMemberMe.mockResolvedValue(EMPTY_MEMBERSHIP);
      getWorkspaceUserProjectsRole.mockRejectedValue({ status: 403, data: { detail: "refused" } });
      await dispatch("online");
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 200));
      });

      expect(getWorkspaceUserProjectsRole).toHaveBeenCalledTimes(2);
      expect(view.queryByText("Not Authorized!")).not.toBeNull();
    });

    it("refuses the project roles request on the first load once, without retrying it", async () => {
      workspaceMemberMe.mockRejectedValue({ status: 403 });
      getWorkspaceUserProjectsRole.mockRejectedValue({ status: 403, data: { detail: "refused" } });
      withRealStore();
      render(page({ errorRetryInterval: 10 }));
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 200));
      });

      expect(getWorkspaceUserProjectsRole).toHaveBeenCalledTimes(1);
    });

    it("retries a project roles request that failed with a 500", async () => {
      getWorkspaceUserProjectsRole.mockRejectedValueOnce({ status: 500 });
      withRealStore();
      render(page({ errorRetryInterval: 10 }));
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 200));
      });

      expect(getWorkspaceUserProjectsRole).toHaveBeenCalledTimes(2);
    });

    it("retries a failed refetch behind the same screen", async () => {
      withRealStore();
      const view = render(page({ errorRetryInterval: 10 }));
      await act(async () => {});
      const content = view.getByTestId("content");

      workspaceMemberMe.mockRejectedValueOnce({ status: 503 });
      await dispatch("online");
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 200));
      });

      expect(workspaceMemberMe).toHaveBeenCalledTimes(3);
      expect(view.getByTestId("content")).toBe(content);
      expect(content.dataset.role).toBe("15");
    });
  });
});
