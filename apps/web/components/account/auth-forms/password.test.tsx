/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { EAuthModes } from "@/helpers/authentication.helper";
import type { EAuthSteps } from "@/helpers/authentication.helper";
import { AuthPasswordForm } from "./password";

// Propel and the blocks are consumed from their builds, which unit suites do
// not have; these stand-ins render enough for the assertions.
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@plane/constants", () => ({
  API_BASE_URL: "",
  E_PASSWORD_STRENGTH: { STRENGTH_VALID: "strength_valid" },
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
vi.mock("@makeplane/propel/icons", () => ({
  CloseCircleOutline: () => null,
  HideOutline: () => null,
  InfoOutline: () => null,
  ShowOutline: () => null,
}));
vi.mock("@makeplane/propel/components/banner", () => ({ Banner: () => null }));
vi.mock("@makeplane/propel/components/button", () => ({ Button: () => null }));
vi.mock("@makeplane/propel/components/icon", () => ({ Icon: () => null }));
vi.mock("@makeplane/propel/components/input-field", () => ({ InputField: () => null }));

const render = (isSMTPConfigured: boolean, mode: EAuthModes = EAuthModes.SIGN_IN) => {
  const element = h(AuthPasswordForm, {
    email: "ada@example.com",
    isSMTPConfigured,
    mode,
    nextPath: undefined,
    handleEmailClear: () => {},
    handleAuthStep: (_step: EAuthSteps) => {},
  });
  const router = createMemoryRouter([{ path: "/", element }], { initialEntries: ["/"] });
  return renderToStaticMarkup(h(RouterProvider, { router }));
};

describe("AuthPasswordForm", () => {
  it("links to the forgot-password page without the email in the URL when SMTP is configured", () => {
    const html = render(true);
    expect(html).toContain('href="/accounts/forgot-password/"');
    expect(html).toContain("auth.common.forgot_password");
    expect(html).not.toContain("ada%40example.com");
    expect(html).not.toMatch(/href="[^"]*email=/);
  });

  it("offers no forgot-password control without SMTP", () => {
    const html = render(false);
    expect(html).not.toContain("/accounts/forgot-password");
    expect(html).not.toContain("auth.common.forgot_password");
    expect(html).not.toContain('id="auth-password-support"');
  });

  it("offers no forgot-password control when signing up", () => {
    expect(render(true, EAuthModes.SIGN_UP)).not.toContain("auth.common.forgot_password");
  });
});
