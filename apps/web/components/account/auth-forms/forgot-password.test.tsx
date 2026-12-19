// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The forgot-password page takes the email from router state or, for a link
 * typed or shared by hand, from the `email` query parameter. The field is
 * prefilled from it, and the email then leaves the address bar and the history
 * entry; other parameters, the hash and the router's state stay.
 */

import type { ReactElement } from "react";
import { cloneElement, createElement as h } from "react";
import { cleanup, render } from "@testing-library/react";
import { createBrowserRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ForgotPasswordForm } from "./forgot-password";

// Propel and the blocks are consumed from their builds, which unit suites do
// not have; these stand-ins render enough for the assertions.
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@plane/blocks/toast", () => ({ setToast: () => undefined }));
vi.mock("@plane/utils", () => ({ checkEmailValidity: () => true }));
vi.mock("@/services/auth.service", () => ({
  AuthService: class {
    sendResetPasswordLink = vi.fn();
  },
}));
vi.mock("@makeplane/propel/icons", () => ({ TickCircleOutline: () => null }));
vi.mock("@makeplane/propel/components/button", () => ({
  Button: ({ label }: { label: string }) => h("button", { type: "submit" }, label),
}));
vi.mock("@makeplane/propel/components/anchor-button", () => ({
  AnchorButton: ({ render: link, label }: { render: ReactElement; label: string }) => cloneElement(link, {}, label),
}));
vi.mock("@makeplane/propel/components/input-field", () => ({
  InputField: ({ id, name, value }: Record<string, string | undefined>) =>
    h("input", { id, name, value, readOnly: true }),
}));
vi.mock("./common/container", () => ({
  FormContainer: ({ children }: { children: unknown }) => h("div", {}, children as never),
}));
vi.mock("./common/header", () => ({ AuthFormHeader: ({ title }: { title: string }) => h("h1", {}, title) }));

const open = (address: string, state: unknown = null) => {
  window.history.replaceState(state, "", address);
  const router = createBrowserRouter([{ path: "/accounts/forgot-password", element: h(ForgotPasswordForm) }]);
  const view = render(h(RouterProvider, { router }));
  return { router, field: view.container.querySelector<HTMLInputElement>("input#email") };
};

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
});

describe("ForgotPasswordForm", () => {
  it("prefills the email from the query, then drops it from the address bar", () => {
    const { field } = open("/accounts/forgot-password/?email=ada%40example.com&next_path=%2Fws#top");

    expect(field?.value).toBe("ada@example.com");
    expect(window.location.href).not.toContain("example.com");
    expect(window.location.pathname).toBe("/accounts/forgot-password/");
    expect(window.location.search).toBe("?next_path=%2Fws");
    expect(window.location.hash).toBe("#top");
  });

  it("keeps the router's state for the entry", () => {
    open("/accounts/forgot-password/?email=ada%40example.com", { usr: { email: "ada@example.com" }, key: "k", idx: 0 });

    expect(window.location.search).toBe("");
    expect(window.history.state).toEqual({ usr: { email: "ada@example.com" }, key: "k", idx: 0 });
  });

  it("prefills from router state and leaves an address without an email as it is", () => {
    const state = { usr: { email: "ada@example.com" }, key: "k", idx: 0 };
    const { field } = open("/accounts/forgot-password/?next_path=%2Fws#top", state);

    expect(field?.value).toBe("ada@example.com");
    expect(`${window.location.pathname}${window.location.search}${window.location.hash}`).toBe(
      "/accounts/forgot-password/?next_path=%2Fws#top"
    );
    expect(window.history.state).toEqual(state);
  });
});
