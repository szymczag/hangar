// @vitest-environment jsdom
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
 *
 * It says what the invitation can still do, and never offers an action the
 * API would refuse.
 */

import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { SWRConfig } from "swr";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { initPromise } from "@plane/i18n";

const ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6";
const DAY = 24 * 60 * 60 * 1000;
const inDays = (days: number) => new Date(Date.now() + days * DAY).toISOString();

type TAction = { label: string; onClick: () => void; disabled?: boolean };

const state = vi.hoisted(() => ({
  search: "",
  user: undefined as { id: string; email: string } | { detail: string } | undefined,
  workspaces: {} as Record<string, { slug: string }>,
  joinWorkspace: vi.fn(),
  getWorkspaceInvitation: vi.fn(),
  fetchWorkspaces: vi.fn(),
  signOut: vi.fn(),
  toast: vi.fn(),
  // One object, as the router hook returns: the redirect effect depends on it.
  router: { push: vi.fn(), replace: vi.fn() },
}));

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(state.search) }));
vi.mock("next/link", () => ({ default: () => null }));
vi.mock("@makeplane/propel/components/anchor-button", () => ({ AnchorButton: () => null }));
vi.mock("@makeplane/propel/components/button", () => ({
  Button: ({ label }: { label: string }) => <span>{label}</span>,
}));
vi.mock("@plane/blocks/empty-state", () => ({
  EmptyStateDetailed: ({
    title,
    description,
    actions,
    customButton,
  }: {
    title: string;
    description?: string;
    actions?: TAction[];
    customButton?: React.ReactNode;
  }) => (
    <div>
      <h3>{title}</h3>
      <p>{description}</p>
      {actions?.map(({ label, onClick, disabled }) => (
        <button key={label} type="button" onClick={onClick} disabled={disabled}>
          {label}
        </button>
      ))}
      {customButton}
    </div>
  ),
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: state.toast }));
vi.mock("@/components/common/logo-spinner", () => ({ LogoSpinner: () => <span>loading</span> }));
vi.mock("@/helpers/authentication.helper", () => ({ EPageTypes: { PUBLIC: "PUBLIC" } }));
vi.mock("@/hooks/store/user", () => ({ useUser: () => ({ data: state.user, signOut: state.signOut }) }));
vi.mock("@/hooks/store/use-workspace", () => ({
  useWorkspace: () => ({ workspaces: state.workspaces, fetchWorkspaces: state.fetchWorkspaces }),
}));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => state.router }));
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

// a response whose fields would aim the join request elsewhere
const invitation = (overrides: Record<string, unknown> = {}) => ({
  id: "../../users/me",
  email: "invitee@example.com",
  responded_at: null,
  expires_at: inDays(3),
  accepted: false,
  workspace: { slug: "../api/elsewhere", name: "Acme" },
  ...overrides,
});

const open = () =>
  render(
    <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0, shouldRetryOnError: false }}>
      <WorkspaceInvitationPage />
    </SWRConfig>
  );
const click = async (label: string) => fireEvent.click(await screen.findByRole("button", { name: label }));
const heading = async (name: string) => expect(await screen.findByRole("heading", { name })).toBeTruthy();

const NOT_ACTIVE = "This invitation link is not active anymore.";
// What the user store holds for a visitor: nothing before the current-user
// request answers, then the body of its 401.
const VISITORS = [
  ["before the store has an answer", undefined],
  ["with the 401 body in the store", { detail: "Authentication credentials were not provided." }],
] as const;

// The real English files, so the assertions read as the page does.
beforeAll(() => initPromise);

beforeEach(() => {
  vi.resetAllMocks();
  state.search = `?invitation_id=${ID}&slug=acme&token=t1`;
  state.user = { id: "u1", email: "invitee@example.com" };
  state.workspaces = {};
  state.getWorkspaceInvitation.mockResolvedValue(invitation());
  state.joinWorkspace.mockResolvedValue({});
  state.fetchWorkspaces.mockResolvedValue([]);
  state.signOut.mockResolvedValue(undefined);
});
afterEach(cleanup);

describe("/workspace-invitations", () => {
  it("joins with the slug and id of the link, not those of the response", async () => {
    open();
    await click("Accept");
    await waitFor(() => expect(state.router.replace).toHaveBeenCalledWith("/acme"));
    expect(state.joinWorkspace).toHaveBeenCalledWith("acme", ID, { accepted: true, token: "t1" });
    // the workspace page finds the workspace in the refreshed list
    expect(state.fetchWorkspaces.mock.invocationCallOrder[0]).toBeLessThan(
      state.router.replace.mock.invocationCallOrder[0]
    );
  });

  it("declines with the slug and id of the link", async () => {
    open();
    await click("Ignore");
    await waitFor(() => expect(state.router.replace).toHaveBeenCalledWith("/"));
    expect(state.joinWorkspace).toHaveBeenCalledWith("acme", ID, { accepted: false, token: "t1" });
  });

  it.each([
    `?invitation_id=${ID}&slug=..%2Fusers%2Fme&token=t1`,
    `?invitation_id=..%2F..%2Fusers%2Fme&slug=acme&token=t1`,
    `?invitation_id=not-a-uuid&slug=acme&token=t1`,
    `?slug=acme&token=t1`,
  ])("sends no request for %s and shows the link as not active", async (search) => {
    state.search = search;
    open();
    await heading(NOT_ACTIVE);
    expect(state.getWorkspaceInvitation).not.toHaveBeenCalled();
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it("takes somebody already in the workspace there, even when the invitation is used up", async () => {
    state.workspaces = { w1: { slug: "acme" } };
    state.getWorkspaceInvitation.mockRejectedValue({ response: { status: 404 } });
    open();
    await waitFor(() => expect(state.router.replace).toHaveBeenCalledWith("/acme"));
    expect(screen.queryByText(NOT_ACTIVE)).toBeNull();
  });

  it("does not follow the link into a workspace the person is not in", async () => {
    state.workspaces = { w1: { slug: "other" } };
    open();
    await heading("You have been invited to Acme");
    expect(state.router.replace).not.toHaveBeenCalled();
  });

  it.each([
    ["past its date", inDays(-1)],
    ["without a date", null],
  ])("offers nothing to accept on an invitation %s", async (_, expires_at) => {
    state.getWorkspaceInvitation.mockResolvedValue(invitation({ expires_at }));
    open();
    await heading("Your invitation to Acme has expired");
    expect(screen.getByText(/Ask the person who invited you to send it again/)).toBeTruthy();
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it("names the invited address to somebody signed in with another, and signs them out", async () => {
    state.user = { id: "u2", email: "other@example.com" };
    open();
    await heading("This invitation is for invitee@example.com");
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
    await click("Sign out");
    expect(state.signOut).toHaveBeenCalled();
  });

  it("compares the address whatever its case", async () => {
    state.user = { id: "u1", email: "Invitee@Example.com" };
    open();
    await heading("You have been invited to Acme");
  });

  // Accepting needs an account: the API client sends the 401 to the sign-in page
  // with this link as next_path, so the page itself must not navigate.
  it.each(VISITORS)("offers a visitor a pending invitation, %s", async (_, user) => {
    state.user = user;
    state.joinWorkspace.mockRejectedValue({ error: "Authentication required to accept workspace invitation" });
    open();
    await heading("You have been invited to Acme");
    await click("Accept");
    await waitFor(() => expect(state.toast).toHaveBeenCalled());
    expect(state.joinWorkspace).toHaveBeenCalledWith("acme", ID, { accepted: true, token: "t1" });
    expect(state.router.replace).not.toHaveBeenCalled();
  });

  it.each(VISITORS)("asks a visitor with an inactive link to sign in, %s", async (_, user) => {
    state.user = user;
    state.getWorkspaceInvitation.mockRejectedValue({ response: { status: 404 } });
    open();
    await heading(NOT_ACTIVE);
    expect(screen.getByText("Sign in to continue")).toBeTruthy();
  });

  it("sends somebody signed in home from an inactive link", async () => {
    state.getWorkspaceInvitation.mockRejectedValue({ response: { status: 404 } });
    open();
    await heading(NOT_ACTIVE);
    expect(screen.getByText("Continue to home")).toBeTruthy();
  });

  it.each([
    ["withdrawn", () => state.getWorkspaceInvitation.mockRejectedValue({ response: { status: 404 } })],
    [
      "declined",
      () =>
        state.getWorkspaceInvitation.mockResolvedValue(invitation({ responded_at: inDays(-1), expires_at: inDays(1) })),
    ],
  ])("shows a %s invitation as not active", async (_, arrange) => {
    arrange();
    open();
    await heading(NOT_ACTIVE);
  });

  it.each([
    ["a server error", { response: { status: 502 } }],
    ["no connection", new Error("Network Error")],
  ])("tells %s from an inactive link and tries again", async (_, failure) => {
    state.getWorkspaceInvitation.mockRejectedValueOnce(failure);
    open();
    await heading("We could not load this invitation.");
    await click("Try again");
    await heading("You have been invited to Acme");
  });

  it("says why accepting failed and what the invitation is now", async () => {
    state.joinWorkspace.mockRejectedValue({ error: "This invitation is no longer active" });
    open();
    await screen.findByRole("button", { name: "Accept" });
    state.getWorkspaceInvitation.mockResolvedValue(invitation({ expires_at: inDays(-1) }));
    await click("Accept");
    await heading("Your invitation to Acme has expired");
    expect(state.toast).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "error",
        message: expect.stringContaining("This invitation is no longer active."),
      })
    );
    expect(state.router.replace).not.toHaveBeenCalled();
  });

  it("answers once however often the button is pressed", async () => {
    state.joinWorkspace.mockReturnValue(new Promise(() => undefined));
    open();
    await click("Accept");
    await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "Accept" }).disabled).toBe(true));
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Ignore" }).disabled).toBe(true);
    await click("Accept");
    expect(state.joinWorkspace).toHaveBeenCalledTimes(1);
  });
});
