/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RouteConfig } from "@react-router/dev/routes";
import { index, layout, route } from "@react-router/dev/routes";
import { AUTH_ROUTE_PATHS } from "./auth-routes";
import { EMBEDDABLE_ROUTE_PATHS } from "./embeddable-routes";

export default [
  index("./page.tsx"),
  route(AUTH_ROUTE_PATHS.forgotPassword, "./accounts/forgot-password/page.tsx"),
  route(AUTH_ROUTE_PATHS.resetPassword, "./accounts/reset-password/page.tsx"),
  route(EMBEDDABLE_ROUTE_PATHS.project, "./[workspaceSlug]/[projectId]/page.tsx"),
  layout("./issues/[anchor]/layout.tsx", [route(EMBEDDABLE_ROUTE_PATHS.board, "./issues/[anchor]/page.tsx")]),
  // Catch-all route for 404 handling
  route("*", "./not-found.tsx"),
] satisfies RouteConfig;
