/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React from "react";
// plane imports
import { DeferredModuleError, deferModule, useDeferredModule } from "@plane/blocks/deferred-module";
import { Loader } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
import type { TChartData, TModuleCompletionChartDistribution } from "@plane/types";
import { renderFormattedDateWithoutYear } from "@plane/utils";

// The chart library loads with the first chart on screen, not with every cycle page (FORK.md row 328).
const deferredAreaChart = deferModule(() => import("@plane/blocks/charts/area-chart"));

type Props = {
  distribution: TModuleCompletionChartDistribution;
  totalIssues: number;
  className?: string;
  plotType: "work_items" | "points";
};

function ProgressChart({ distribution, totalIssues, className = "", plotType }: Props) {
  const { t } = useTranslation();
  const { module: chart, hasFailed } = useDeferredModule(deferredAreaChart);

  const chartData: TChartData<string, string>[] = Object.keys(distribution ?? []).map((key, index) => ({
    name: renderFormattedDateWithoutYear(key),
    current: distribution[key] ?? 0,
    ideal: totalIssues * (1 - index / (Object.keys(distribution ?? []).length - 1)),
  }));

  if (!chart)
    return hasFailed ? (
      <DeferredModuleError />
    ) : (
      <Loader className="h-[370px] w-full">
        <span className="sr-only">{t("loading")}</span>
        <Loader.Item width="100%" height="100%" />
      </Loader>
    );

  return (
    <div className={`flex w-full items-center justify-center ${className}`}>
      <chart.AreaChart
        data={chartData}
        areas={[
          {
            key: "current",
            label: t(`project_cycles.progress_chart.current_${plotType}`),
            strokeColor: "#3F76FF",
            fill: "#3F76FF33",
            fillOpacity: 1,
            showDot: true,
            smoothCurves: true,
            strokeOpacity: 1,
            stackId: "bar-one",
          },
          {
            key: "ideal",
            label: t(`project_cycles.progress_chart.ideal_${plotType}`),
            strokeColor: "#A9BBD0",
            fill: "#A9BBD0",
            fillOpacity: 0,
            showDot: true,
            smoothCurves: true,
            strokeOpacity: 1,
            stackId: "bar-two",
            style: {
              strokeDasharray: "6, 3",
              strokeWidth: 1,
            },
          },
        ]}
        xAxis={{ key: "name", label: t("date") }}
        yAxis={{ key: "current", label: t("common.completion") }}
        margin={{ bottom: 30 }}
        className="h-[370px] w-full"
        legend={{
          align: "center",
          verticalAlign: "bottom",
          layout: "horizontal",
          wrapperStyles: {
            marginTop: 20,
          },
        }}
      />
    </div>
  );
}

export default ProgressChart;
