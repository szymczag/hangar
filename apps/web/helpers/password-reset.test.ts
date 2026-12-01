/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it, vi } from "vitest";
import { addressWithoutResetLink, clearResetLinkFromAddressBar } from "./password-reset";

// A UUID's urlsafe_base64_encode and a PasswordResetTokenGenerator token.
const UID = "MDE5MmY0YTAtN2U0Ny03YzNhLWI2NzQtNTZmYjM5ZDBjNjA4";
const TOKEN = "cz1k2a-4b3c1f0e9d8c7b6a5f4e3d2c1b0a9f8e";

describe("addressWithoutResetLink", () => {
  it("drops the uid and token and keeps the rest", () => {
    expect(
      addressWithoutResetLink(`https://hangar.test/accounts/reset-password/?uidb64=${UID}&token=${TOKEN}&email=a%40b.c`)
    ).toBe("/accounts/reset-password/?email=a%40b.c");
  });

  it("leaves an address without a link as it is", () => {
    expect(addressWithoutResetLink("https://hangar.test/accounts/reset-password/?error_code=5125")).toBe(
      "/accounts/reset-password/?error_code=5125"
    );
  });
});

describe("clearResetLinkFromAddressBar", () => {
  it("replaces the current history entry, keeping its state", () => {
    const state = { idx: 3, key: "k", usr: null };
    const replaceState = vi.fn();
    clearResetLinkFromAddressBar({
      history: { state, replaceState } as unknown as History,
      location: { href: `https://hangar.test/accounts/reset-password/?uidb64=${UID}&token=${TOKEN}` } as Location,
    });

    expect(replaceState).toHaveBeenCalledTimes(1);
    expect(replaceState).toHaveBeenCalledWith(state, "", "/accounts/reset-password/");
  });

  it("leaves an address without a link alone", () => {
    const replaceState = vi.fn();
    clearResetLinkFromAddressBar({
      history: { state: null, replaceState } as unknown as History,
      location: { href: "https://hangar.test/accounts/reset-password/?email=a%40b.c" } as Location,
    });
    expect(replaceState).not.toHaveBeenCalled();
  });
});
