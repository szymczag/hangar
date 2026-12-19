/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The invitation page puts the slug and invitation_id of the link into API
 * request paths. Only a workspace slug and a UUID are used, and the join
 * request and the redirect after it come from those checked values, never
 * from the invitation the API returns.
 */

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6";

type TAction = { label: string; onClick: () => void };

const state = vi.hoisted(() => ({
  search: "",
  swrKey: undefined as unknown,
  fetcher: undefined as unknown,
  detail: undefined as Record<string, unknown> | undefined,
  actions: [] as { label: string; onClick: () => void }[],
  joinWorkspace: vi.fn(async (..._args: unknown[]) => ({})),
  getWorkspaceInvitation: vi.fn(async (..._args: unknown[]) => ({})),
  push: vi.fn(),
}));

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(state.search) }));
vi.mock("swr", () => ({
  default: (key: unknown, fetcher: unknown) => {
    state.swrKey = key;
    state.fetcher = fetcher;
    return { data: key ? state.detail : undefined, error: undefined };
  },
}));
vi.mock("@makeplane/propel/components/anchor-button", () => ({ AnchorButton: () => null }));
vi.mock("@makeplane/propel/components/button", () => ({ Button: () => null }));
vi.mock("@plane/blocks/empty-state", () => ({
  EmptyStateDetailed: ({ title, actions }: { title: string; actions?: TAction[] }) => {
    state.actions = actions ?? [];
    return <div>{title}</div>;
  },
}));
vi.mock("@/components/common/logo-spinner", () => ({ LogoSpinner: () => null }));
vi.mock("@/helpers/authentication.helper", () => ({ EPageTypes: { PUBLIC: "PUBLIC" } }));
vi.mock("@/hooks/store/user", () => ({ useUser: () => ({ data: { email: "invitee@example.com" } }) }));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => ({ push: state.push }) }));
vi.mock("@/hooks/store/use-instance", () => ({ useInstance: () => ({ config: undefined }) }));
vi.mock("@/helpers/external-links", () => ({ showExternalLinks: () => false }));
vi.mock("@/lib/wrappers/authentication-wrapper", () => ({
  AuthenticationWrapper: ({ children }: React.PropsWithChildren) => <>{children}</>,
}));
vi.mock("@/services/workspace.service", () => ({
  WorkspaceService: class {
    joinWorkspace = state.joinWorkspace;
    getWorkspaceInvitation = state.getWorkspaceInvitation;
  },
}));

import WorkspaceInvitationPage from "./page";

const render = () => renderToStaticMarkup(<WorkspaceInvitationPage />);
const click = (label: string) => state.actions.find((action) => action.label === label)?.onClick();

describe("/workspace-invitations", () => {
  beforeEach(() => {
    state.search = `?invitation_id=${ID}&slug=acme&token=t1`;
    state.swrKey = undefined;
    state.fetcher = undefined;
    state.actions = [];
    state.joinWorkspace.mockClear();
    state.getWorkspaceInvitation.mockClear();
    state.push.mockClear();
    // a response whose fields would aim the join request elsewhere
    state.detail = {
      id: "../../users/me",
      email: "invitee@example.com",
      responded_at: null,
      accepted: false,
      workspace: { slug: "../api/elsewhere", name: "Acme" },
    };
  });

  it("joins with the slug and id of the link, not those of the response", async () => {
    render();
    click("Accept");
    await vi.waitFor(() => expect(state.push).toHaveBeenCalledWith("/acme"));
    expect(state.joinWorkspace).toHaveBeenCalledWith("acme", ID, { accepted: true, token: "t1" });
  });

  it("declines with the slug and id of the link", async () => {
    render();
    click("Ignore");
    await vi.waitFor(() => expect(state.push).toHaveBeenCalledWith("/"));
    expect(state.joinWorkspace).toHaveBeenCalledWith("acme", ID, { accepted: false, token: "t1" });
  });

  it.each([
    `?invitation_id=${ID}&slug=..%2Fusers%2Fme&token=t1`,
    `?invitation_id=..%2F..%2Fusers%2Fme&slug=acme&token=t1`,
    `?invitation_id=not-a-uuid&slug=acme&token=t1`,
    `?slug=acme&token=t1`,
  ])("sends no request for %s and shows the link as not active", (search) => {
    state.search = search;
    const html = render();
    expect(state.swrKey).toBeFalsy();
    expect(state.fetcher).toBeNull();
    expect(state.actions).toEqual([]);
    expect(html).toContain("This invitation link is not active anymore.");
  });
});
