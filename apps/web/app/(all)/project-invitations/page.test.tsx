// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The page a project invitation email links to. It says what the invitation can
 * still do and, when the API refuses to add the person, why. The requests and
 * the redirect are built from the checked link, never from the API's answer.
 */

import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../../../packages/i18n/src/locales/en/project.json";

const ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6";
const PROJECT = "9b2f7c1e-0d3a-4f5b-8c6d-7e8f9a0b1c2d";
const LINK = { slug: "acme", projectId: PROJECT, invitationId: ID, token: "t1" };
const PROJECT_PATH = `/acme/projects/${PROJECT}/issues`;
const DAY = 24 * 60 * 60 * 1000;
const inDays = (days: number) => new Date(Date.now() + days * DAY).toISOString();

type TAction = { label: string; onClick: () => void; disabled?: boolean };

const state = vi.hoisted(() => ({
  search: "",
  user: undefined as { id: string; email: string } | { detail: string } | undefined,
  profile: undefined as { is_onboarded: boolean } | undefined,
  read: vi.fn(),
  answer: vi.fn(),
  fetchWorkspaces: vi.fn(),
  signOut: vi.fn(),
  toast: vi.fn(),
  router: { push: vi.fn(), replace: vi.fn() },
}));

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(state.search) }));
vi.mock("next/link", () => ({ default: () => null }));
// The English text with its placeholders filled in, or the key when there is none.
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, values: Record<string, string> = {}) => {
      const text = (en.project_invitation as Record<string, string>)[key.replace("project_invitation.", "")] ?? key;
      return text.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    },
  }),
}));
vi.mock("@makeplane/propel/components/button", () => ({
  Button: ({ label, render: link }: { label: string; render: React.ReactElement<{ href: string }> }) => (
    <a href={link.props.href}>{label}</a>
  ),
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
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ data: state.user, signOut: state.signOut }),
  useUserProfile: () => ({ data: state.profile }),
}));
vi.mock("@/hooks/store/use-workspace", () => ({ useWorkspace: () => ({ fetchWorkspaces: state.fetchWorkspaces }) }));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => state.router }));
vi.mock("@/lib/wrappers/authentication-wrapper", () => ({
  AuthenticationWrapper: ({ children }: React.PropsWithChildren) => <>{children}</>,
}));
vi.mock("@/services/project/project-member.service", () => ({
  default: { getProjectInvitation: state.read, answerProjectInvitation: state.answer },
}));

import ProjectInvitationPage from "./page";

// An answer whose ids would aim the join request and the redirect elsewhere.
const invitation = (overrides: Record<string, unknown> = {}) => ({
  id: "../../users/me",
  project: { id: "../elsewhere", name: "Apollo" },
  workspace: { id: "w1", slug: "../api/elsewhere", name: "Acme" },
  role: 15,
  accepted: false,
  responded_at: null,
  expires_at: inDays(3),
  is_invitee: true,
  ...overrides,
});

const open = () =>
  render(
    <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0, shouldRetryOnError: false }}>
      <ProjectInvitationPage />
    </SWRConfig>
  );
const click = async (label: string) => fireEvent.click(await screen.findByRole("button", { name: label }));
const heading = async (name: string) => expect(await screen.findByRole("heading", { name })).toBeTruthy();
const link = (name: string) => screen.getByRole("link", { name }).getAttribute("href");

const INVITED = "You have been invited to Apollo";
const NOT_ACTIVE = "This invitation link is not active anymore";
// What the user store holds for a visitor: nothing before the current-user
// request answers, then the body of its 401.
const VISITORS = [
  ["before the store has an answer", undefined],
  ["with the 401 body in the store", { detail: "Authentication credentials were not provided." }],
] as const;

beforeEach(() => {
  vi.resetAllMocks();
  state.search = `?invitation_id=${ID}&slug=acme&project_id=${PROJECT}&token=t1`;
  state.user = { id: "u1", email: "invitee@example.com" };
  state.profile = { is_onboarded: true };
  state.read.mockResolvedValue(invitation());
  state.answer.mockResolvedValue({});
  state.fetchWorkspaces.mockResolvedValue([]);
  state.signOut.mockResolvedValue(undefined);
});
afterEach(cleanup);

describe("/project-invitations", () => {
  it("accepts with the parts of the link and opens the project", async () => {
    open();
    await heading(INVITED);
    expect(screen.getByText(/this project in the Acme workspace\. The invitation is valid until/)).toBeTruthy();
    await click("Accept");
    await waitFor(() => expect(state.router.replace).toHaveBeenCalledWith(PROJECT_PATH));
    expect(state.answer).toHaveBeenCalledWith(LINK, { accepted: true, token: "t1" });
    // the project page finds the workspace in the refreshed list
    expect(state.fetchWorkspaces.mock.invocationCallOrder[0]).toBeLessThan(
      state.router.replace.mock.invocationCallOrder[0]
    );
  });

  it("takes a new account to the project through onboarding", async () => {
    state.profile = { is_onboarded: false };
    open();
    await click("Accept");
    await waitFor(() =>
      expect(state.router.replace).toHaveBeenCalledWith(`/onboarding?next_path=${encodeURIComponent(PROJECT_PATH)}`)
    );
  });

  it("declines and goes home", async () => {
    open();
    await click("Ignore");
    await waitFor(() => expect(state.router.replace).toHaveBeenCalledWith("/"));
    expect(state.answer).toHaveBeenCalledWith(LINK, { accepted: false, token: "t1" });
    expect(state.fetchWorkspaces).not.toHaveBeenCalled();
  });

  it.each([
    `?invitation_id=${ID}&slug=..%2Fusers%2Fme&project_id=${PROJECT}&token=t1`,
    `?invitation_id=${ID}&slug=acme&project_id=..%2Fusers&token=t1`,
    `?invitation_id=${ID}&slug=acme&project_id=${PROJECT}`,
  ])("sends no request for %s", async (search) => {
    state.search = search;
    open();
    await heading(NOT_ACTIVE);
    expect(state.read).not.toHaveBeenCalled();
  });

  // Accepting needs an account: the API client sends the 401 to the sign-in page
  // with this link as next_path, so the page itself must not navigate.
  it.each(VISITORS)("offers a visitor the invitation, %s", async (_, user) => {
    state.user = user;
    state.read.mockResolvedValue(invitation({ is_invitee: null }));
    state.answer.mockRejectedValue({ error: "Authentication required to accept project invitation" });
    open();
    await click("Accept");
    await waitFor(() => expect(state.toast).toHaveBeenCalled());
    expect(state.router.replace).not.toHaveBeenCalled();
  });

  it("offers nothing to another account, and signs it out", async () => {
    state.user = { id: "u2", email: "other@example.com" };
    state.read.mockResolvedValue(invitation({ is_invitee: false }));
    open();
    await heading("This invitation is for another account");
    expect(screen.getByText(/You are signed in as other@example\.com/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
    await click("sign_out");
    expect(state.signOut).toHaveBeenCalled();
  });

  it("opens the project from an invitation the person accepted", async () => {
    state.read.mockResolvedValue(invitation({ accepted: true, responded_at: inDays(-9), expires_at: inDays(-3) }));
    open();
    await heading("You have already accepted the invitation to Apollo");
    expect(link("open_project")).toBe(PROJECT_PATH);
  });

  it.each([
    ["the person declined", { responded_at: inDays(-1) }],
    ["somebody else accepted", { accepted: true, responded_at: inDays(-1), is_invitee: false }],
  ])("says that an invitation %s is answered", async (_, overrides) => {
    state.read.mockResolvedValue(invitation(overrides));
    open();
    await heading("This invitation has already been answered");
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it("says how to renew an expired invitation", async () => {
    state.read.mockResolvedValue(invitation({ expires_at: inDays(-1) }));
    open();
    await heading("Your invitation to Apollo has expired");
    expect(screen.getByText(/valid for seven days.*withdraw it and invite you again/)).toBeTruthy();
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it.each([
    ["Continue to home", { id: "u1", email: "invitee@example.com" }],
    ["Sign in to continue", undefined],
  ])("shows a withdrawn invitation as not active and offers: %s", async (label, user) => {
    state.user = user;
    state.read.mockRejectedValue({ response: { status: 404 } });
    open();
    await heading(NOT_ACTIVE);
    expect(link(label)).toBe("/");
  });

  it.each([
    ["workspace_invitation_required", "You need an invitation to the Acme workspace first"],
    ["sender_cannot_invite", "This invitation cannot add you to the Acme workspace"],
  ])("gives the reason of a %s refusal", async (code, title) => {
    state.answer.mockRejectedValue({ error: "refused", code });
    open();
    await click("Accept");
    await heading(title);
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
    expect(state.toast).not.toHaveBeenCalled();
    expect(state.router.replace).not.toHaveBeenCalled();
  });

  it("shows what the invitation is now when answering fails", async () => {
    state.answer.mockRejectedValue({ error: "This invitation has expired" });
    open();
    await screen.findByRole("button", { name: "Accept" });
    state.read.mockResolvedValue(invitation({ expires_at: inDays(-1) }));
    await click("Accept");
    await heading("Your invitation to Apollo has expired");
    expect(state.toast).toHaveBeenCalledWith(expect.objectContaining({ type: "error" }));
  });

  it("tells a server error from an inactive link and tries again", async () => {
    state.read.mockRejectedValueOnce({ response: { status: 502 } });
    open();
    await heading("We could not load this invitation");
    await click("Try again");
    await heading(INVITED);
  });

  it("answers once however often the button is pressed", async () => {
    state.answer.mockReturnValue(new Promise(() => undefined));
    open();
    await click("Accept");
    await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "Accept" }).disabled).toBe(true));
    await click("Accept");
    expect(state.answer).toHaveBeenCalledTimes(1);
  });
});
