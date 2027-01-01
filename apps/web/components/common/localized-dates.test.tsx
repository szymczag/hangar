/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
// @vitest-environment jsdom

import { act, cleanup, render, screen } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ChartXAxisDateGrouping } from "@plane/constants";
import { initPromise, setLanguage } from "@plane/i18n";
import type { ChartXAxisProperty, IUser, TChartDatum } from "@plane/types";
import { parseChartData } from "@/components/chart/utils";
import { MergedDateDisplay } from "@/components/dropdowns/merged-date";
import { MonthChartView } from "@/components/gantt-chart/chart/views/month";
import { QuarterChartView } from "@/components/gantt-chart/chart/views/quarter";
import { WeekChartView } from "@/components/gantt-chart/chart/views/week";
import { getMonthsBetweenTwoDates, getWeeksBetweenTwoDates } from "@/components/gantt-chart/views";
import { UserGreetingsView } from "@/components/home/user-greetings";
import { MaintenanceBar } from "@/plane-web/components/instance/maintenance-bar";
import { DayLabel } from "@/components/issues/issue-layouts/calendar/day-tile";
import { CalendarWeekHeader } from "@/components/issues/issue-layouts/calendar/week-header";

const timeline = vi.hoisted(() => ({ renderView: undefined as unknown }));
vi.mock("@/hooks/use-timeline-chart", () => ({
  useTimeLineChartStore: () => ({ currentViewData: { data: { dayWidth: 20 } }, renderView: timeline.renderView }),
}));
vi.mock("@plane/services", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  InstanceMaintenanceService: class {
    retrieve = () =>
      Promise.resolve({
        notice: {
          message: "Upgrade",
          severity: "info",
          starts_at: new Date(2027, 0, 1, 22).toISOString(),
          ends_at: new Date(2027, 0, 1, 23).toISOString(),
          fingerprint: "1",
        },
      });
  },
}));
vi.mock("@/hooks/store/user", () => ({ useUserProfile: () => ({ data: { start_of_the_week: 1 } }) }));

const START = new Date(2027, 0, 4);
const END = new Date(2027, 1, 28);

const text = (element: React.ReactElement) => {
  const { container } = render(element);
  // `Intl` puts thin spaces around a range's dash
  return () => container.textContent?.replace(/\s/g, " ");
};

describe("dates on screen", () => {
  beforeAll(() => initPromise);
  beforeEach(() => vi.useFakeTimers({ now: new Date(2026, 5, 15, 9), toFake: ["Date"] }));
  afterEach(async () => {
    cleanup();
    vi.useRealTimers();
    await setLanguage("en");
  });
  afterAll(() => setLanguage("en"));

  it("change with the language in a component that shows no translated text", async () => {
    const shown = text(<MergedDateDisplay startDate="2027-01-24" endDate="2027-02-06" />);
    expect(shown()).toBe("Jan 24 - Feb 06, 2027");
    await act(() => setLanguage("ja"));
    expect(shown()).toContain("2027/01/24");
    await act(() => setLanguage("en"));
    expect(shown()).toBe("Jan 24 - Feb 06, 2027");
  });

  it("greet in the app language", async () => {
    const shown = text(<UserGreetingsView user={{ first_name: "Ada", user_timezone: "UTC" } as IUser} />);
    expect(shown()).toContain("Monday, Jun 15 ");
    await act(() => setLanguage("pl"));
    expect(shown()).toContain("poniedziałek, 15 cze ");
  });

  it("name the calendar columns from the user's first day of the week", async () => {
    const shown = text(<CalendarWeekHeader isLoading={false} showWeekends />);
    expect(shown()).toBe("MonTueWedThuFriSatSun");
    await act(() => setLanguage("pl"));
    expect(shown()).toBe("pon.wt.śr.czw.pt.sob.niedz.");
  });

  it("put the month of a first day where the language has it", async () => {
    const shown = text(<DayLabel date={new Date(2027, 0, 1)} isToday={false} />);
    const today = text(<DayLabel date={new Date(2027, 0, 1)} isToday />);
    expect([shown(), today()]).toEqual(["Jan1", "Jan1"]);
    await act(() => setLanguage("pl"));
    expect([shown(), today()]).toEqual(["1 sty", "sty1"]);
  });

  it("name the timeline's months and days, also those generated before the language came", async () => {
    const views = [
      [WeekChartView, getWeeksBetweenTwoDates(START, START, true, 1)],
      [MonthChartView, { months: getMonthsBetweenTwoDates(START, END), weeks: getWeeksBetweenTwoDates(START, END) }],
      [QuarterChartView, getMonthsBetweenTwoDates(START, new Date(2027, 8, 1))],
    ] as const;
    const shown = () =>
      views.map(([View, renderView]) => {
        timeline.renderView = renderView;
        const shownText = text(<View />)();
        cleanup();
        return shownText;
      });

    const english = shown();
    expect(english[0]).toBe("Jan 2027Week 2M4T5W6Th7F8Sa9Su10");
    expect(english[1]).toContain("January 2027February 2027");
    expect(english[2]).toContain("Jan - Mar 2027Q1janfebmar");
    expect(english[2]).toContain("augsept");

    await act(() => setLanguage("pl"));
    const polish = shown();
    expect(polish[0]).toBe("sty 2027Week 2pon.4wt.5śr.6czw.7pt.8sob.9niedz.10");
    expect(polish[1]).toContain("styczeń 2027luty 2027");
    expect(polish[2]).toContain("sty 2027 – mar 2027Q1stylutmar");
  });

  it("announce the maintenance window in the app language", async () => {
    render(<MaintenanceBar />);
    // In English the browser picks the variant, so only Polish is the same everywhere.
    await screen.findByText("Upgrade");
    await act(() => setLanguage("pl"));
    expect(screen.getByText("1 sty, 22:00 – 23:00")).toBeDefined();
  });

  it("label chart points without touching their keys", async () => {
    await setLanguage("pl");
    const chart = parseChartData(
      { data: [{ key: "2027-01-01", name: "2027-01-01", count: 1 } as unknown as TChartDatum], schema: {} },
      "CREATED_AT" as ChartXAxisProperty,
      undefined,
      ChartXAxisDateGrouping.MONTH
    );
    expect(chart.data).toEqual([{ key: "2027-01-01", name: "sty 2027", count: 1 }]);
  });
});
