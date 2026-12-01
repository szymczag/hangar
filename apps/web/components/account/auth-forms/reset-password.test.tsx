/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactElement, ReactNode } from "react";
import { cloneElement, createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ResetPasswordForm } from "./reset-password";

// Propel and the blocks are consumed from their builds, which unit suites do
// not have; these stand-ins render the attributes the assertions read.
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@plane/constants", () => ({
  // Same-origin, as every bundled deployment serves the API.
  API_BASE_URL: "",
  E_PASSWORD_STRENGTH: { STRENGTH_VALID: "strength_valid" },
  PASSWORD_MIN_LENGTH: 8,
  SUPPORT_EMAIL: "support@hangar.test",
}));
vi.mock("@/services/auth.service", () => ({
  AuthService: class {
    requestCSRFToken = () => new Promise(() => {});
  },
}));
vi.mock("@plane/blocks/auth", () => ({
  PasswordStrengthIndicator: () => null,
  usePasswordStrength: () => ({ strength: "empty" }),
}));
vi.mock("@makeplane/propel/icons", () => ({ HideOutline: () => null, ShowOutline: () => null }));
vi.mock("@makeplane/propel/components/banner", () => ({
  Banner: ({ description }: { description: ReactNode }) => h("div", { role: "alert" }, description),
}));
vi.mock("@makeplane/propel/components/button", () => ({
  Button: ({ label, type, disabled }: { label: string; type: "submit" | "button"; disabled?: boolean }) =>
    h("button", { type, disabled }, label),
}));
vi.mock("@makeplane/propel/components/anchor-button", () => ({
  AnchorButton: ({ render, label }: { render: ReactElement; label: string }) => cloneElement(render, {}, label),
}));
vi.mock("@makeplane/propel/components/input-field", () => ({
  InputField: ({ id, name, type, value, disabled }: Record<string, string | boolean | undefined>) =>
    h("input", { id, name, type, value, disabled, readOnly: true }),
}));
vi.mock("./common/container", () => ({
  FormContainer: ({ children }: { children: ReactNode }) => h("div", {}, children),
}));
vi.mock("./common/header", () => ({ AuthFormHeader: ({ title }: { title: string }) => h("h1", {}, title) }));

const UID = "MDE5MmY0YTAtN2U0Ny03YzNhLWI2NzQtNTZmYjM5ZDBjNjA4";
const TOKEN = "cz1k2a-4b3c1f0e9d8c7b6a5f4e3d2c1b0a9f8e";

const render = (search: string) => {
  const router = createMemoryRouter([{ path: "/accounts/reset-password", element: h(ResetPasswordForm) }], {
    initialEntries: [`/accounts/reset-password${search}`],
  });
  return renderToStaticMarkup(h(RouterProvider, { router }));
};

const occurrences = (html: string, needle: string) => html.split(needle).length - 1;

describe("ResetPasswordForm", () => {
  it("posts a well-formed link to the app reset endpoint and nowhere else", () => {
    const html = render(`?uidb64=${UID}&token=${TOKEN}&email=ada%40example.com`);

    expect(html).toContain(`action="/auth/reset-password/${UID}/${TOKEN}/"`);
    expect(html).toMatch(/<form[^>]*method="POST"/);
    // The token and uid appear once: in the form's action, never in a link or a field.
    expect(occurrences(html, TOKEN)).toBe(1);
    expect(occurrences(html, UID)).toBe(1);
    expect(html).not.toContain('name="uidb64"');
    expect(html).not.toContain('name="token"');
    expect(html).toContain('value="ada@example.com"');
    expect(html).not.toContain('role="alert"');
  });

  it("keeps the submit disabled until the CSRF token and a strong, confirmed password are there", () => {
    const html = render(`?uidb64=${UID}&token=${TOKEN}`);
    expect(html).toMatch(/<button[^>]*type="submit"[^>]*disabled/);
  });

  it.each([
    ["no link", ""],
    ["no token", `?uidb64=${UID}`],
    ["a slash in the token", `?uidb64=${UID}&token=../../sign-in`],
    ["a query in the token", `?uidb64=${UID}&token=${encodeURIComponent("abc-12?next=x")}`],
    ["an encoded slash in the uid", `?uidb64=MQ%252F&token=${TOKEN}`],
    ["upper-case hex", `?uidb64=${UID}&token=cz1k2a-ABCDEF`],
  ])("renders no form for %s, only the invalid-link banner and a way to ask again", (_case, search) => {
    const html = render(search);
    expect(html).not.toContain("<form");
    expect(html).not.toContain("/auth/reset-password/");
    expect(html).toContain('role="alert"');
    expect(html).toContain("Invalid password token");
    expect(html).toContain('href="/accounts/forgot-password/"');
  });

  it.each([
    ["5125", "Invalid password token"],
    ["5021", "Please use a stronger password."],
  ])("shows the endpoint's error %s in a banner", (code, message) => {
    const html = render(`?error_code=${code}`);
    expect(html).toContain(message);
  });
});
