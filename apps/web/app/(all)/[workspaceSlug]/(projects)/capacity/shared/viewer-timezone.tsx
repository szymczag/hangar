/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { createContext, useContext } from "react";
import { observer } from "mobx-react";
import { useUser } from "@/hooks/store/user";

const isTimeZone = (value: string | null | undefined): value is string => {
  if (!value) return false;
  try {
    return Intl.DateTimeFormat("en", { timeZone: value }).resolvedOptions().timeZone !== "";
  } catch {
    return false;
  }
};

/**
 * The zone the planner and the Workshop sessions widget show times in.
 *
 * The profile's zone when it names a real one, otherwise the browser's. The
 * planner used to fall back to UTC while the widget always used the browser,
 * so the same session read as two different times on two screens.
 */
export function resolveViewerTimezone(profileTimezone: string | null | undefined): string {
  if (isTimeZone(profileTimezone)) return profileTimezone;
  const browser = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return isTimeZone(browser) ? browser : "UTC";
}

const ViewerTimezone = createContext<string | null>(null);

/** Reads the provider when there is one, and the signed-in profile otherwise. */
export function useViewerTimezone(): string {
  const provided = useContext(ViewerTimezone);
  const { data: user } = useUser();
  return provided ?? resolveViewerTimezone(user?.user_timezone);
}

export const ViewerTimezoneProvider = observer(function ViewerTimezoneProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const { data: user } = useUser();
  const timeZone = resolveViewerTimezone(user?.user_timezone);
  return <ViewerTimezone.Provider value={timeZone}>{children}</ViewerTimezone.Provider>;
});
