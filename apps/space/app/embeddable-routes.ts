/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// The routes a published board is served from, and so the only pages another
// site may frame (HANGAR_SPACE_FRAME_ANCESTORS). routes.ts declares them with
// these paths and entry.server.tsx compares the matched route against them, so
// a board route renamed in one place cannot silently lose or gain framing.
// Every other page (sign-in, not found, errors) is framed by this origin only.
export const EMBEDDABLE_ROUTE_PATHS = {
  // A published view, by its anchor.
  board: "issues/:anchor",
  // A project's published view, which redirects to its anchor. The pattern
  // matches any two-segment path, and every such path counts as embeddable, so
  // this route must stay a redirect shell (a spinner while its client loader
  // redirects): no sign-in form or other content may render on it.
  project: ":workspaceSlug/:projectId",
} as const;

export const isEmbeddableRoutePath = (path: string | undefined) =>
  path !== undefined && (Object.values(EMBEDDABLE_ROUTE_PATHS) as string[]).includes(path);
