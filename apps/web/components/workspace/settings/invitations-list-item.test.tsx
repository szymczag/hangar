// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The row tells the sender whether an invitation still works, and offers to
 * send it again to whoever the API would let do it.
 */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { runInAction } from "mobx";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IWorkspaceMemberInvitation } from "@plane/types";
import type { CoreRootStore } from "@/store/root.store";
import { WorkspaceMemberStore } from "@/store/member/workspace/workspace-member.store";

const DAY = 24 * 60 * 60 * 1000;
const inDays = (days: number) => new Date(Date.now() + days * DAY).toISOString();
const ADMIN = 20;
const MEMBER = 15;

const state = vi.hoisted(() => ({
  store: undefined as unknown,
  role: 20,
  membersCanInvite: false,
  resend: vi.fn(),
  toast: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme" }) }));
vi.mock("@/hooks/store/use-member", () => ({ useMember: () => ({ workspace: state.store }) }));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { members_can_invite: state.membersCanInvite } }),
}));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ data: { id: "me" } }),
  useUserPermissions: () => ({ workspaceInfoBySlug: () => ({ role: state.role }) }),
}));
vi.mock("@/services/workspace.service", () => ({
  WorkspaceService: class {
    resendWorkspaceInvitation = state.resend;
  },
}));
vi.mock("@/components/workspace/confirm-workspace-member-remove", () => ({ ConfirmWorkspaceMemberRemove: () => null }));
vi.mock("@plane/blocks/select", () => {
  const Select = () => null;
  Select.Trigger = () => null;
  return { Select, SelectDropdownPlacementContext: { Provider: ({ children }: React.PropsWithChildren) => children } };
});
vi.mock("@plane/blocks/toast", () => ({ setToast: state.toast, useCopyWithToast: () => vi.fn() }));
// English strings, so the assertions read as the page does.
vi.mock("@plane/i18n", async () => {
  const common = await import("../../../../../packages/i18n/src/locales/en/common.json");
  const settings = await import("../../../../../packages/i18n/src/locales/en/workspace-settings.json");
  const strings: unknown = { ...common.default, ...settings.default };
  const t = (key: string, params: Record<string, string> = {}) => {
    const text = key.split(".").reduce((node, part) => (node as Record<string, unknown> | undefined)?.[part], strings);
    return String(text ?? key).replace(/\{(\w+)\}/g, (_, name: string) => params[name]);
  };
  return { useTranslation: () => ({ t }) };
});

import { WorkspaceInvitationsListItem } from "./invitations-list-item";

const row = (overrides: Partial<IWorkspaceMemberInvitation> = {}) => {
  const invitation = {
    id: "i1",
    email: "invitee@example.com",
    role: MEMBER,
    accepted: false,
    responded_at: null,
    expires_at: inDays(3),
    invite_link: "/workspace-invitations/?token=old",
    created_by: "me",
    ...overrides,
  } as unknown as IWorkspaceMemberInvitation;
  const store = new WorkspaceMemberStore(
    {} as never,
    { router: { workspaceSlug: "acme" } } as unknown as CoreRootStore
  );
  runInAction(() => {
    store.workspaceMemberInvitations = { acme: [invitation] };
  });
  state.store = store;
  render(<WorkspaceInvitationsListItem invitationId="i1" />);
  return invitation;
};
const resendButton = () => screen.queryByRole("button", { name: /Resend/ });
const openMenu = async () => {
  fireEvent.click(screen.getByRole("button", { name: /more/i }));
  await screen.findByRole("menu");
  return screen.getAllByRole("menuitem").map((item) => item.textContent);
};

beforeEach(() => {
  vi.resetAllMocks();
  // jsdom has neither, and the menu measures and animates itself.
  Element.prototype.getAnimations = () => [];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  );
  state.role = ADMIN;
  state.membersCanInvite = false;
});
afterEach(cleanup);

describe("workspace invitation row", () => {
  it("shows a pending invitation with its expiry, and resends it from the menu", async () => {
    row();
    expect(screen.getByText("Pending")).toBeTruthy();
    expect(screen.getByText(/^Expires /)).toBeTruthy();
    expect(resendButton()).toBeNull();
    expect(await openMenu()).toEqual(["Copy link", "Resend", "Remove"]);
  });

  it("shows an expired invitation as expired, with a button that renews the row", async () => {
    const invitation = row({ expires_at: inDays(-1) });
    expect(screen.queryByText("Pending")).toBeNull();
    expect(screen.getByText("Expired")).toBeTruthy();
    expect(screen.getByText(/^Expired .*\d{4}$/)).toBeTruthy();
    state.resend.mockResolvedValue({ ...invitation, expires_at: inDays(7) });

    fireEvent.click(resendButton()!);

    await waitFor(() => expect(screen.getByText("Pending")).toBeTruthy());
    expect(state.resend).toHaveBeenCalledWith("acme", "i1");
    expect(resendButton()).toBeNull();
    expect(state.toast).toHaveBeenCalledWith(
      expect.objectContaining({ type: "success", message: "Invitation sent again to invitee@example.com" })
    );
  });

  it("offers no link to copy once expired", async () => {
    row({ expires_at: inDays(-1) });
    expect(await openMenu()).toEqual(["Remove"]);
  });

  it("offers a declined invitation only for removal", async () => {
    row({ responded_at: new Date(), expires_at: inDays(3) });
    expect(screen.getByText("Declined")).toBeTruthy();
    expect(resendButton()).toBeNull();
    expect(await openMenu()).toEqual(["Remove"]);
  });

  it("says why resending failed and leaves the row as it was", async () => {
    row({ expires_at: inDays(-1) });
    state.resend.mockRejectedValue({ error: "This invitation was sent less than a minute ago" });
    fireEvent.click(resendButton()!);
    await waitFor(() =>
      expect(state.toast).toHaveBeenCalledWith(
        expect.objectContaining({ type: "error", message: "This invitation was sent less than a minute ago" })
      )
    );
    expect(screen.getByText("Expired")).toBeTruthy();
  });

  it.each([
    ["their own", "me", true, true],
    ["somebody else's", "other", true, false],
    ["their own while members may not invite", "me", false, false],
  ])("lets a member resend %s", (_, created_by, membersCanInvite, offered) => {
    state.role = MEMBER;
    state.membersCanInvite = membersCanInvite;
    row({ expires_at: inDays(-1), created_by });
    expect(resendButton() !== null).toBe(offered);
  });
});
