/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Outlet, useLocation } from "react-router";
import { ViewerTimezoneProvider } from "./shared/viewer-timezone";
import { CalendarOutline } from "@makeplane/propel/icons";
import { Breadcrumbs } from "@plane/blocks/breadcrumb";
import { Header } from "@plane/blocks/layout";
import { useTranslation } from "@plane/i18n";
import { BreadcrumbLink } from "@/components/common/breadcrumb-link";
import { AppHeader } from "@/components/core/app-header";
import { ContentWrapper } from "@/components/core/content-wrapper";

/**
 * One layout wraps three routes, so the crumb has to say which one you are on.
 * Derived from the path rather than passed down, because the layout renders
 * above the route that would know.
 */
function useCapacityCrumb() {
  const { pathname } = useLocation();
  const { t } = useTranslation();
  if (pathname.includes("/capacity/team")) return t("workshop_planner.sidebar.team_capacity");
  if (pathname.includes("/capacity/planner")) return t("workshop_planner.sidebar.planner");
  if (pathname.includes("/capacity/reports")) return t("workshop_planner.sidebar.reports");
  if (pathname.includes("/capacity/imports")) return t("workshop_planner.sidebar.imports");
  return t("workshop_planner.sidebar.my_capacity");
}

function CapacityHeader() {
  const label = useCapacityCrumb();
  return (
    <Header>
      <Header.LeftItem>
        <Breadcrumbs>
          <Breadcrumbs.Item
            component={<BreadcrumbLink label={label} icon={<CalendarOutline className="size-4 text-tertiary" />} />}
          />
        </Breadcrumbs>
      </Header.LeftItem>
    </Header>
  );
}

export default function CapacityLayout() {
  return (
    <ViewerTimezoneProvider>
      <AppHeader header={<CapacityHeader />} />
      <ContentWrapper>
        <Outlet />
      </ContentWrapper>
    </ViewerTimezoneProvider>
  );
}
