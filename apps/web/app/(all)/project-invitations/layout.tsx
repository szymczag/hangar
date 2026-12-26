/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Outlet } from "react-router";
import type { Route } from "./+types/layout";

export default function ProjectInvitationsLayout() {
  return <Outlet />;
}

export const meta: Route.MetaFunction = () => [{ title: "Project Invitations" }];
