/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { readFileSync } from "node:fs";

export type VisualFixtures = {
  /** The instant everything seeded is anchored to, and the clock the browser is given. */
  clock: string;
  workspace: { slug: string; id: string };
  project: { id: string; identifier: string };
  /** The seeded Workshop work item, which carries three sessions. */
  workshop: { id: string; name: string; sessions: number };
  /** Display names of the seeded trainers, in ledger order. */
  trainers: string[];
  /** The admin's saved Workshop plans, newest first; the first is attached to the seeded Workshop. */
  plans: { id: string; title: string }[];
  copyTarget: { id: string };
  /** The published board (space): its anchor, its work items in order, and the one the peek opens. */
  publishedBoard: { anchor: string; workItems: string[]; peekId: string };
  /** Names of the seeded work items, in the order they were created. */
  workItems: string[];
  /** Names of the seeded saved views, one in the project and one in the workspace. */
  views: { project: string; workspace: string };
  /** The seeded cycles: one completed before the clock, one draft without dates. */
  cycles: { completed: { id: string; name: string }; draft: { id: string; name: string } };
  /** The seeded module. */
  module: { id: string; name: string };
  /** The pending intake work item (its work item id, which the intake page addresses it by). */
  intake: { id: string; name: string };
  /** The seeded project pages, by id and name, the first with a little of everything. */
  pages: { ids: string[]; names: string[] };
  /** The dark user's private page with one callout, and the text inside it. */
  calloutPage: { id: string; text: string };
  /**
   * The admin's private page for the editor menu stories, and the text each
   * story finds its node by: a selectable sentence, a link, a code block, a
   * callout and the paragraph before the empty one the typing stories use.
   */
  editorMenusPage: {
    id: string;
    selection: string;
    link: string;
    linkHref: string;
    code: string;
    callout: string;
    lastParagraph: string;
  };
  /** The text the seeded sticky opens with. */
  sticky: string;
  /** The work item the light user's two (read) inbox notifications are about. */
  notifications: { workItem: string; count: number };
  /** The home page's recents, as the recents endpoint would serve them: a work item, a page and a project. */
  recents: { id: string; entity_name: string; entity_identifier: string; visited_at: string; entity_data: unknown }[];
  /** The comment on the first work item. */
  comment: string;
  /** Custom property names on the Task type, in sort order. */
  properties: string[];
  /** Shared quick links, split by whether the light user has hidden them. */
  sharedLinks: { visible: string[]; hidden: string[] };
  /** Email addresses of the seeded, unanswered workspace invitations. */
  invitations: string[];
  users: Record<string, { id: string; email: string; sessionCookie?: string; adminSessionCookie?: string }>;
  /** A reset link for the dark user; used once, by the security suite's reset story. */
  passwordReset: { email: string; uidb64: string; token: string };
  /**
   * A reset link for the admin; used once, by the security suite's last
   * project. No story that runs before it may complete an interactive sign-in
   * as the admin: the login updates last_login, which the token covers.
   */
  webPasswordReset: { email: string; uidb64: string; token: string };
};

let cached: VisualFixtures | undefined;

/**
 * What the seed created, written by the API container onto a shared volume.
 *
 * The seed owns this file because it owns the data; the alternative -- letting
 * the tests describe what they expect to exist -- is two descriptions that have
 * to agree, which is a bug waiting to be written.
 */
export function fixtures(): VisualFixtures {
  if (cached) return cached;
  const path = process.env.VR_FIXTURES ?? "/vr/fixtures.json";
  try {
    cached = JSON.parse(readFileSync(path, "utf8")) as VisualFixtures;
  } catch (error) {
    throw new Error(
      `Could not read the seed manifest at ${path}. The API container writes it after seeding; ` +
        `if it is missing, the stack came up without seeding. (${String(error)})`,
      { cause: error }
    );
  }
  return cached;
}
