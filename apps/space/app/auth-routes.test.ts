/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  AUTH_ROUTE_PATHS,
  DEFAULT_REFERRER_POLICY,
  RESET_PAGE_REFERRER_POLICY,
  referrerPolicyFor,
} from "./auth-routes";
import { EMBEDDABLE_ROUTE_PATHS, isEmbeddableRoutePath } from "./embeddable-routes";
import routes from "./routes";

const PASSWORD_RESET_PY = fileURLToPath(
  new URL("../../api/plane/authentication/utils/password_reset.py", import.meta.url)
);

describe("password reset routes", () => {
  it("serves the page the API mails space reset links to", () => {
    const source = readFileSync(PASSWORD_RESET_PY, "utf8");
    const page = /^RESET_PAGE_PATH = "([^"]+)"$/m.exec(source)?.[1];
    expect(page).toBe(`${AUTH_ROUTE_PATHS.resetPassword}/`);
  });

  it("declares both pages", () => {
    const paths = routes.map((route) => route.path);
    expect(paths).toContain(AUTH_ROUTE_PATHS.forgotPassword);
    expect(paths).toContain(AUTH_ROUTE_PATHS.resetPassword);
  });

  it("never lets another site frame them", () => {
    for (const path of Object.values(AUTH_ROUTE_PATHS)) {
      expect(isEmbeddableRoutePath(path)).toBe(false);
      expect(Object.values(EMBEDDABLE_ROUTE_PATHS)).not.toContain(path);
    }
  });
});

describe("referrerPolicyFor", () => {
  it("sends only the origin from the reset page, never no-referrer", () => {
    // no-referrer would make the form's POST carry `Origin: null`, which the
    // API's CSRF check refuses (test_space_password_reset_flow.py).
    expect(referrerPolicyFor(AUTH_ROUTE_PATHS.resetPassword)).toBe("strict-origin");
    expect(RESET_PAGE_REFERRER_POLICY).toBe("strict-origin");
  });

  it.each([undefined, AUTH_ROUTE_PATHS.forgotPassword, EMBEDDABLE_ROUTE_PATHS.board, "*"])(
    "keeps strict-origin-when-cross-origin on %s",
    (path) => {
      expect(referrerPolicyFor(path)).toBe(DEFAULT_REFERRER_POLICY);
      expect(DEFAULT_REFERRER_POLICY).toBe("strict-origin-when-cross-origin");
    }
  );
});
