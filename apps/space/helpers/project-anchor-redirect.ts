/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Where /<workspace>/<project> sends the visitor. The API gives a published
// project's anchor only to a signed-in member of the project: without a
// session it answers 401, and to anyone else 404, as for a project that is not
// published.
//
// - Anchor found: the board, /issues/<anchor>, keeping `board` and `peekId`.
// - 401 in a top-level page: sign-in, coming back here afterwards.
// - 401 in a frame: not found. The sign-in page may be framed by this instance
//   only, and a page cannot open a new window without a click.
// - Anything else: not found.

export type ProjectAnchorLookup =
  | { ok: true; entityName: string | undefined; anchor: string | undefined }
  | { ok: false; status: number | undefined };

type ProjectAnchorRedirect = {
  workspaceSlug: string;
  projectId: string;
  search: URLSearchParams;
  framed: boolean;
  lookup: ProjectAnchorLookup;
};

export const NOT_FOUND_PATH = "/404";

export const projectAnchorRedirectPath = ({
  workspaceSlug,
  projectId,
  search,
  framed,
  lookup,
}: ProjectAnchorRedirect): string => {
  const kept = new URLSearchParams();
  for (const key of ["board", "peekId"]) {
    const value = search.get(key);
    if (value) kept.append(key, value);
  }
  const query = kept.toString() ? `?${kept.toString()}` : "";

  if (lookup.ok) {
    if (lookup.entityName !== "project" || !lookup.anchor) return NOT_FOUND_PATH;
    return `/issues/${encodeURIComponent(lookup.anchor)}${query}`;
  }

  if (lookup.status === 401 && !framed) {
    const here = `/${encodeURIComponent(workspaceSlug)}/${encodeURIComponent(projectId)}${query}`;
    return `/?${new URLSearchParams({ next_path: here }).toString()}`;
  }

  return NOT_FOUND_PATH;
};
