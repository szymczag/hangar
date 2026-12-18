/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it, vi } from "vitest";
import {
  addressWithoutResetLink,
  clearEmailFromAddressBar,
  clearResetLinkFromAddressBar,
  emailFromNavigation,
  resetPasswordAction,
} from "./password-reset";

const API = "https://hangar.test";
// A UUID's urlsafe_base64_encode and a PasswordResetTokenGenerator token.
const UID = "MDE5MmY0YTAtN2U0Ny03YzNhLWI2NzQtNTZmYjM5ZDBjNjA4";
const TOKEN = "cz1k2a-4b3c1f0e9d8c7b6a5f4e3d2c1b0a9f8e";

describe("resetPasswordAction", () => {
  it("posts a well-formed link to the app reset endpoint", () => {
    expect(resetPasswordAction(API, UID, TOKEN)).toBe(`${API}/auth/reset-password/${UID}/${TOKEN}/`);
  });

  it("keeps a relative API base relative", () => {
    expect(resetPasswordAction("", UID, TOKEN)).toBe(`/auth/reset-password/${UID}/${TOKEN}/`);
  });

  it.each([
    ["no uid", null, TOKEN],
    ["no token", UID, null],
    ["an empty token", UID, ""],
    ["a dot segment", UID, ".."],
    ["a slash in the token", UID, "abc/../../sign-in"],
    ["a query in the token", UID, "abc-12?next=x"],
    ["padding in the uid", `${UID}==`, TOKEN],
    ["an encoded slash in the uid", "MQ%2F", TOKEN],
    ["upper-case hex", UID, "cz1k2a-ABCDEF"],
    ["a uid longer than 64 characters", "A".repeat(65), TOKEN],
    ["a token without its hash", UID, "cz1k2a-"],
  ])("refuses %s", (_case, uidb64, token) => {
    expect(resetPasswordAction(API, uidb64, token)).toBeUndefined();
  });
});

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

describe("emailFromNavigation", () => {
  it("prefers the email the sign-in form passed in router state", () => {
    expect(emailFromNavigation({ email: "ada@example.com" }, "other@example.com")).toBe("ada@example.com");
  });

  it.each([
    [null, "typed@example.com", "typed@example.com"],
    [{ email: 42 }, "typed@example.com", "typed@example.com"],
    [{ email: "" }, null, ""],
    [undefined, null, ""],
  ])("falls back to the query parameter, then to empty (%j, %j)", (state, query, expected) => {
    expect(emailFromNavigation(state, query)).toBe(expected);
  });
});

describe("clearEmailFromAddressBar", () => {
  it("drops the email from the current history entry, keeping the rest and the state", () => {
    const state = { idx: 1, key: "k", usr: { email: "ada@example.com" } };
    const replaceState = vi.fn();
    clearEmailFromAddressBar({
      history: { state, replaceState } as unknown as History,
      location: { href: "https://hangar.test/accounts/forgot-password/?email=a%40b.c&next_path=%2Fws#top" } as Location,
    });

    expect(replaceState).toHaveBeenCalledTimes(1);
    expect(replaceState).toHaveBeenCalledWith(state, "", "/accounts/forgot-password/?next_path=%2Fws#top");
  });

  it("leaves an address without an email alone", () => {
    const replaceState = vi.fn();
    clearEmailFromAddressBar({
      history: { state: null, replaceState } as unknown as History,
      location: { href: "https://hangar.test/accounts/forgot-password/?next_path=%2Fws" } as Location,
    });
    expect(replaceState).not.toHaveBeenCalled();
  });
});
