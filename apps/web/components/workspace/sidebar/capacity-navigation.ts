/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { IWorkspaceSidebarNavigationItem } from "@plane/constants";
import { EUserWorkspaceRoles } from "@plane/types";

const PLANNERS = [EUserWorkspaceRoles.ADMIN, EUserWorkspaceRoles.MEMBER];

/**
 * The capacity destinations in the workspace menu, shown when the instance
 * turns capacity on. They have no pin preference on the server, so the menu
 * passes their keys as always-shown items.
 */
export const CAPACITY_SIDEBAR_ITEMS: IWorkspaceSidebarNavigationItem[] = [
  {
    key: "capacity-personal",
    labelTranslationKey: "workshop_planner.sidebar.my_capacity",
    href: "/capacity/",
    access: PLANNERS,
    // Every capacity page sits below this one, so only the page itself counts.
    highlight: (pathname, url) => pathname === url,
  },
  {
    key: "capacity-team",
    labelTranslationKey: "workshop_planner.sidebar.team_capacity",
    href: "/capacity/team/",
    access: PLANNERS,
    highlight: (pathname, url) => pathname.includes(url),
  },
  {
    key: "capacity-planner",
    labelTranslationKey: "workshop_planner.sidebar.planner",
    href: "/capacity/planner/",
    access: PLANNERS,
    highlight: (pathname, url) => pathname.includes(url),
  },
  {
    key: "capacity-reports",
    labelTranslationKey: "workshop_planner.sidebar.reports",
    href: "/capacity/reports/",
    access: PLANNERS,
    highlight: (pathname, url) => pathname.includes(url),
  },
  {
    // Administrator-only: the listing carries calendar titles, which the rest
    // of the product deliberately does not show.
    key: "capacity-imports",
    labelTranslationKey: "workshop_planner.sidebar.imports",
    href: "/capacity/imports/",
    access: [EUserWorkspaceRoles.ADMIN],
    highlight: (pathname, url) => pathname.includes(url),
  },
];

export const CAPACITY_SIDEBAR_KEYS = CAPACITY_SIDEBAR_ITEMS.map((item) => item.key);
