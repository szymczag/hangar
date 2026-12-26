// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * What the app shows when the first request of a page load fails (#751). A 429
 * is not a failed start: the page says so and comes back by itself. Every other
 * failure keeps the "didn't start correctly" screen. The store and SWR are the
 * real ones; only the request is replaced.
 */

import { act, cleanup, render, screen } from "@testing-library/react";
import { AxiosError, AxiosHeaders } from "axios";
import { SWRConfig, useSWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const getInstanceInfo = vi.hoisted(() => vi.fn());
const state = vi.hoisted(() => ({ store: undefined as unknown }));

vi.mock("@/services/instance.service", () => ({
  InstanceService: class {
    getInstanceInfo = getInstanceInfo;
  },
}));
vi.mock("@/hooks/store/use-instance", () => ({ useInstance: () => state.store }));
vi.mock("@/components/common/logo-spinner", () => ({ LogoSpinner: () => <p>loading</p> }));
vi.mock("@/components/instance/not-ready-view", () => ({ InstanceNotReady: () => <p>set up</p> }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: "light" }) }));

import { InstanceStore } from "@/store/instance.store";
import InstanceWrapper from "./instance-wrapper";

const READY = { instance: { is_setup_done: true }, config: {} };
const TOO_MANY = "instance_rate_limited.title";
const NOT_STARTED = /didn't start correctly/;

const failure = (status: number, headers: Record<string, string> = {}) =>
  new AxiosError("refused", undefined, undefined, undefined, {
    status,
    statusText: "",
    data: {},
    headers: new AxiosHeaders(headers),
    config: { headers: new AxiosHeaders() },
  });

let revalidate: () => Promise<unknown>;
const Page = () => {
  const { mutate } = useSWRConfig();
  revalidate = () => mutate("INSTANCE_INFORMATION");
  return null;
};

const open = async () => {
  render(
    <SWRConfig value={{ provider: () => new Map() }}>
      <Page />
      <InstanceWrapper>
        <p>the app</p>
      </InstanceWrapper>
    </SWRConfig>
  );
  await pass(0);
};
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

describe("InstanceWrapper", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(Math, "random").mockReturnValue(0);
    getInstanceInfo.mockReset();
    state.store = new InstanceStore();
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("names a 429, waits as long as it is told to, and opens the app by itself", async () => {
    getInstanceInfo.mockRejectedValueOnce(failure(429, { "Retry-After": "20" })).mockResolvedValue(READY);
    await open();
    expect(screen.queryByText(TOO_MANY)).not.toBeNull();
    expect(screen.queryByText(NOT_STARTED)).toBeNull();

    await pass(19_000);
    expect(getInstanceInfo).toHaveBeenCalledTimes(1);

    await pass(1_000);
    expect(getInstanceInfo).toHaveBeenCalledTimes(2);
    expect(screen.queryByText("the app")).not.toBeNull();
    expect(screen.queryByText(TOO_MANY)).toBeNull();
  });

  it("keeps trying while it is refused, without going back to the loading screen", async () => {
    getInstanceInfo.mockRejectedValueOnce(failure(429, { "Retry-After": "5" }));
    await open();
    // Refused as well, after a second.
    const refuseLater = () =>
      new Promise((_, reject) => setTimeout(() => reject(failure(429, { "Retry-After": "5" })), 1_000));
    getInstanceInfo.mockImplementationOnce(refuseLater).mockResolvedValue(READY);

    await pass(5_000);
    expect(getInstanceInfo).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(TOO_MANY)).not.toBeNull();

    await pass(6_000);
    expect(screen.queryByText("the app")).not.toBeNull();
  });

  it("keeps a single retry when the browser goes offline and online meanwhile", async () => {
    getInstanceInfo.mockRejectedValue(failure(429, { "Retry-After": "20" }));
    await open();
    const reconnect = () => {
      window.dispatchEvent(new Event("offline"));
      window.dispatchEvent(new Event("online"));
      return pass(1_000);
    };
    await reconnect();
    await reconnect();
    await reconnect();
    // Each "online" reads once; only the last refusal schedules a retry.
    expect(getInstanceInfo).toHaveBeenCalledTimes(4);
    await pass(20_000);
    expect(getInstanceInfo).toHaveBeenCalledTimes(5);

    cleanup();
    await pass(60_000);
    expect(getInstanceInfo).toHaveBeenCalledTimes(5);
  });

  it("drops the waiting retry when an earlier read succeeds", async () => {
    getInstanceInfo.mockRejectedValueOnce(failure(429, { "Retry-After": "20" })).mockResolvedValue(READY);
    await open();
    window.dispatchEvent(new Event("online"));
    await pass(0);
    expect(screen.queryByText("the app")).not.toBeNull();

    await pass(60_000);
    expect(getInstanceInfo).toHaveBeenCalledTimes(2);
  });

  it.each([500, 502, 404])("keeps the failure screen for a %i", async (status) => {
    getInstanceInfo.mockRejectedValue(failure(status));
    await open();
    expect(screen.queryByText(NOT_STARTED)).not.toBeNull();
    expect(screen.queryByText(TOO_MANY)).toBeNull();
  });

  it("keeps the failure screen, and its own retry, when nothing answers", async () => {
    getInstanceInfo.mockRejectedValueOnce(new AxiosError("Network Error")).mockResolvedValue(READY);
    await open();
    expect(screen.queryByText(NOT_STARTED)).not.toBeNull();

    await pass(10_000);
    expect(screen.queryByText("the app")).not.toBeNull();
  });

  it("shows the failure screen when a retry fails for another reason", async () => {
    getInstanceInfo.mockRejectedValueOnce(failure(429, { "Retry-After": "5" })).mockRejectedValue(failure(500));
    await open();
    await pass(5_000);
    expect(screen.queryByText(NOT_STARTED)).not.toBeNull();
  });

  it.each([
    ["the app", READY],
    ["set up", { ...READY, instance: { is_setup_done: false } }],
  ])("leaves '%s' in place when a later request is refused with a 429", async (page, info) => {
    getInstanceInfo.mockResolvedValueOnce(info).mockRejectedValue(failure(429, { "Retry-After": "30" }));
    await open();
    expect(screen.queryByText(page)).not.toBeNull();

    await act(() => revalidate().catch(() => undefined));
    await pass(0);
    expect(getInstanceInfo).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(page)).not.toBeNull();
    expect(screen.queryByText(TOO_MANY)).toBeNull();
    expect(screen.queryByText(NOT_STARTED)).toBeNull();
  });
});
