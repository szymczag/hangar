// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The set-password gate: a visitor without a session is sent to sign-in with
 * the page as next_path, and the sign-in side follows next_path only when it
 * passes isValidNextPath, so the round trip cannot be turned into an open
 * redirect. isValidNextPath is the real one from @plane/utils, not a mock.
 *
 * An account that already has a password has nothing to set: it changes the
 * password in the security settings, whether or not it has finished
 * onboarding, instead of meeting a form the API refuses (PASSWORD_ALREADY_SET).
 *
 * Every redirect is one replace, made after the page commits (FORK.md row
 * 230). The wrapper used to push during render, and React Router 8.5 renders
 * the outgoing page again on every location change while the next page is
 * still pending, so a signed-in visitor on "/" pushed the workspace thousands
 * of times a second and never arrived.
 */

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { cleanup, render as renderClient } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type TRouterCall = { method: "push" | "replace"; to: string };

const createRouter = (calls: TRouterCall[]) => ({
  push: (to: string) => calls.push({ method: "push", to }),
  replace: (to: string) => calls.push({ method: "replace", to }),
});

const state = vi.hoisted(() => ({
  user: undefined as Record<string, unknown> | undefined,
  profile: undefined as Record<string, unknown> | undefined,
  settings: undefined as Record<string, unknown> | undefined,
  workspaces: {} as Record<string, { slug: string }>,
  pathname: "/accounts/set-password",
  nextPath: null as string | null,
  // Any other query on the committed location; changing it changes the location.
  search: "",
  calls: [] as { method: "push" | "replace"; to: string }[],
  router: undefined as unknown,
}));

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("swr", () => ({ default: () => ({ isLoading: false }) }));
vi.mock("next/navigation", () => ({
  usePathname: () => state.pathname,
  useSearchParams: () => {
    const params = new URLSearchParams(state.search);
    if (state.nextPath !== null) params.set("next_path", state.nextPath);
    return params;
  },
}));
// The real helper pulls in next/link for its error messages; only the enum matters here.
vi.mock("@/helpers/authentication.helper", () => ({
  EPageTypes: {
    PUBLIC: "PUBLIC",
    NON_AUTHENTICATED: "NON_AUTHENTICATED",
    SET_PASSWORD: "SET_PASSWORD",
    ONBOARDING: "ONBOARDING",
    AUTHENTICATED: "AUTHENTICATED",
  },
}));
vi.mock("@/components/common/logo-spinner", () => ({ LogoSpinner: () => null }));
vi.mock("@/hooks/store/use-workspace", () => ({
  useWorkspace: () => ({ loader: false, workspaces: state.workspaces }),
}));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ isLoading: false, data: state.user, fetchCurrentUser: async () => state.user }),
  useUserProfile: () => ({ data: state.profile }),
  useUserSettings: () => ({ data: state.settings }),
}));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => state.router }));

import { EPageTypes } from "@/helpers/authentication.helper";
import { AuthenticationWrapper } from "./authentication-wrapper";

const page = (pageType: EPageTypes) => (
  <AuthenticationWrapper pageType={pageType}>
    <div data-testid="content" />
  </AuthenticationWrapper>
);

const render = (pageType: EPageTypes) => renderClient(page(pageType)).container.innerHTML;

const pushed = () => state.calls.map(({ to }) => to);

beforeEach(() => {
  state.user = undefined;
  state.profile = undefined;
  state.settings = undefined;
  state.workspaces = {};
  state.pathname = "/accounts/set-password";
  state.nextPath = null;
  state.search = "";
  state.calls = [];
  state.router = createRouter(state.calls);
});

afterEach(() => cleanup());

describe("set-password authentication gate", () => {
  it("sends a visitor without a session to sign-in, returning to the page", () => {
    const html = render(EPageTypes.SET_PASSWORD);
    expect(html).not.toContain("content");
    expect(pushed()).toEqual(["/?next_path=/accounts/set-password"]);
  });

  it("shows the page to a signed-in account that has no password yet", () => {
    state.user = { id: "u1", is_password_autoset: true };
    state.profile = { id: "p1", is_onboarded: true };
    const html = render(EPageTypes.SET_PASSWORD);
    expect(html).toContain("content");
    expect(pushed()).toEqual([]);
  });

  it.each([
    ["an onboarded", { id: "p1", is_onboarded: true }],
    ["a not yet onboarded", { id: "p1", is_onboarded: false }],
  ])("sends %s account that already has a password to the security settings", (_label, profile) => {
    state.user = { id: "u1", is_password_autoset: false };
    state.profile = profile;
    const html = render(EPageTypes.SET_PASSWORD);
    expect(html).not.toContain("content");
    expect(pushed()).toEqual(["/settings/profile/security"]);
  });

  it("sign-in follows a same-origin next_path back to the page", () => {
    state.user = { id: "u1", is_password_autoset: true };
    state.profile = { id: "p1", is_onboarded: true };
    state.nextPath = "/accounts/set-password";
    render(EPageTypes.NON_AUTHENTICATED);
    expect(pushed()).toEqual(["/accounts/set-password"]);
  });

  it.each(["//example.com/accounts/set-password", "https://example.com/", "http:example.com", "javascript:alert(1)"])(
    "sign-in ignores the off-site next_path %s",
    (nextPath) => {
      state.user = { id: "u1", is_password_autoset: true };
      state.profile = { id: "p1", is_onboarded: true };
      state.nextPath = nextPath;
      render(EPageTypes.NON_AUTHENTICATED);
      expect(pushed()).toEqual(["/create-workspace"]);
    }
  );
});

describe("signed-in visitor on the sign-in page", () => {
  beforeEach(() => {
    state.pathname = "/";
    state.user = { id: "u1", is_password_autoset: false };
    state.profile = { id: "p1", is_onboarded: true };
    state.settings = { workspace: { last_workspace_slug: "hangar-vr" } };
    state.workspaces = { w1: { slug: "hangar-vr" } };
  });

  it("is sent to the workspace with exactly one replace, however often the page renders", () => {
    const view = renderClient(page(EPageTypes.NON_AUTHENTICATED));
    expect(view.container.innerHTML).not.toContain("content");
    // The outgoing page renders again while the navigation is pending: on
    // every location change, and with a router shim of a new identity.
    for (let i = 0; i < 50; i++) {
      if (i % 10 === 0) state.router = createRouter(state.calls);
      view.rerender(page(EPageTypes.NON_AUTHENTICATED));
    }
    expect(state.calls).toEqual([{ method: "replace", to: "/hangar-vr" }]);
  });

  it("never navigates while rendering", () => {
    const html = renderToStaticMarkup(page(EPageTypes.NON_AUTHENTICATED));
    expect(html).toBe("");
    expect(state.calls).toEqual([]);
  });

  it("is sent to onboarding, once, when not yet onboarded", () => {
    state.profile = { id: "p1", is_onboarded: false };
    const view = renderClient(page(EPageTypes.NON_AUTHENTICATED));
    view.rerender(page(EPageTypes.NON_AUTHENTICATED));
    expect(state.calls).toEqual([{ method: "replace", to: "/onboarding" }]);
  });

  // A new account that came from an invite link accepts it there, with the
  // token from the link, before onboarding.
  it("follows a same-origin next_path, query included, when not yet onboarded", () => {
    state.profile = { id: "p1", is_onboarded: false };
    state.nextPath = "/workspace-invitations/?invitation_id=i1&slug=acme&token=t1";
    renderClient(page(EPageTypes.NON_AUTHENTICATED));
    expect(state.calls).toEqual([
      { method: "replace", to: "/workspace-invitations/?invitation_id=i1&slug=acme&token=t1" },
    ]);
  });

  it("goes to onboarding instead of an off-site next_path when not yet onboarded", () => {
    state.profile = { id: "p1", is_onboarded: false };
    state.nextPath = "//example.com/workspace-invitations/";
    renderClient(page(EPageTypes.NON_AUTHENTICATED));
    expect(state.calls).toEqual([{ method: "replace", to: "/onboarding" }]);
  });

  it("sees the page it opened when signed out", () => {
    state.user = undefined;
    state.profile = undefined;
    const html = render(EPageTypes.NON_AUTHENTICATED);
    expect(html).toContain("content");
    expect(state.calls).toEqual([]);
  });
});

describe("a redirect that is lost", () => {
  beforeEach(() => {
    state.pathname = "/";
    state.user = { id: "u1", is_password_autoset: false };
    state.profile = { id: "p1", is_onboarded: true };
    state.settings = { workspace: { last_workspace_slug: "hangar-vr" } };
    state.workspaces = { w1: { slug: "hangar-vr" } };
  });

  it("is asked for once more when the location changes without reaching it", () => {
    // The router records the replace and never navigates: the first one is dropped.
    const view = renderClient(page(EPageTypes.NON_AUTHENTICATED));
    view.rerender(page(EPageTypes.NON_AUTHENTICATED));
    expect(state.calls).toEqual([{ method: "replace", to: "/hangar-vr" }]);

    // The page is still here, at a new location that is not the destination.
    state.search = "?ref=bookmark";
    for (let i = 0; i < 10; i++) view.rerender(page(EPageTypes.NON_AUTHENTICATED));
    expect(state.calls).toEqual([
      { method: "replace", to: "/hangar-vr" },
      { method: "replace", to: "/hangar-vr" },
    ]);
    expect(view.container.innerHTML).not.toContain("content");
  });
});

describe("authenticated page gate", () => {
  beforeEach(() => {
    state.pathname = "/hangar-vr/projects";
  });

  it("sends a visitor without a session to sign-in, returning to the page", () => {
    const view = renderClient(page(EPageTypes.AUTHENTICATED));
    view.rerender(page(EPageTypes.AUTHENTICATED));
    expect(view.container.innerHTML).not.toContain("content");
    expect(state.calls).toEqual([{ method: "replace", to: "/?next_path=/hangar-vr/projects" }]);
  });

  it("sends a signed-in account that has not finished onboarding to onboarding", () => {
    state.user = { id: "u1", is_password_autoset: false };
    state.profile = { id: "p1", is_onboarded: false };
    const view = renderClient(page(EPageTypes.AUTHENTICATED));
    view.rerender(page(EPageTypes.AUTHENTICATED));
    expect(view.container.innerHTML).not.toContain("content");
    expect(state.calls).toEqual([{ method: "replace", to: "/onboarding" }]);
  });

  it("shows the page to an onboarded account", () => {
    state.user = { id: "u1", is_password_autoset: false };
    state.profile = { id: "p1", is_onboarded: true };
    expect(render(EPageTypes.AUTHENTICATED)).toContain("content");
    expect(state.calls).toEqual([]);
  });
});
