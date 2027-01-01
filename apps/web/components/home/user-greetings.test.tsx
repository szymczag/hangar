/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { initPromise, setLanguage } from "@plane/i18n";
import type { IUser } from "@plane/types";
import { UserGreetingsView as HomeGreeting } from "./user-greetings";
import { UserGreetingsView as UserGreeting } from "../user/user-greetings";

const user = { first_name: "Jan", last_name: "Kowalski", user_timezone: "UTC" } as IUser;

/** The real locale files: the greeting is one phrase per part of day, never glued from words. */
describe("user greeting", () => {
  beforeAll(() => initPromise);
  afterEach(() => vi.useRealTimers());
  afterAll(() => setLanguage("en"));

  it.each([
    ["en", 8, "Good morning"],
    ["en", 14, "Good afternoon"],
    ["en", 20, "Good evening"],
    ["pl", 8, "Dzień dobry"],
    ["pl", 14, "Dzień dobry"],
    ["pl", 20, "Dobry wieczór"],
  ] as const)("in %s at %i:00 says %s", async (language, hour, greeting) => {
    await setLanguage(language);
    vi.useFakeTimers({ now: new Date(2026, 0, 15, hour) });
    for (const Greeting of [HomeGreeting, UserGreeting])
      expect(renderToStaticMarkup(<Greeting user={user} />)).toContain(`>${greeting}, Jan Kowalski</h2>`);
  });
});
