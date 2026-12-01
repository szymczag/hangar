/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * /sign-in forwards to sign-in at "/" with its query (FORK.md row 230). The
 * app password reset ends at /sign-in?success=True, and the notice that says
 * so is read from that query.
 */

import { describe, expect, it } from "vitest";
import { clientLoader } from "./sign-in";

const locationFor = (url: string): string | null => {
  try {
    clientLoader({ request: new Request(url) } as Parameters<typeof clientLoader>[0]);
  } catch (response) {
    return (response as Response).headers.get("Location");
  }
  throw new Error("clientLoader did not redirect");
};

describe("/sign-in", () => {
  it("keeps the password reset success flag", () => {
    expect(locationFor("http://hangar.test/sign-in?success=True")).toBe("/?success=True");
  });

  it("goes to sign-in unchanged without a query", () => {
    expect(locationFor("http://hangar.test/sign-in")).toBe("/");
  });
});
