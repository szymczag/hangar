/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import type { TCalendarSyncState } from "@/services/capacity.service";

/**
 * What the shared training calendar currently says about this session.
 *
 * One line per trainer rather than one verdict per session: a session delivered
 * by two people can have one invitation sent and the other blocked on somebody
 * who never connected Google, and "partly synced" tells nobody whom to chase.
 *
 * Renders nothing at all when write-back is off or the session is new, because
 * an empty state here would be a promise the feature is not making.
 */

const TONE: Record<TCalendarSyncState["state"], string> = {
  synced: "text-secondary",
  pending: "text-secondary",
  failed: "text-danger-primary",
  blocked_no_writer: "text-danger-primary",
  blocked: "text-danger-primary",
};

// Why a blocked row is blocked, in terms of what somebody can do about it.
const REASONS = new Set(["trainer_not_connected", "writer_changed", "rule_removed"]);

export function CalendarSyncBadges({
  states,
  nameFor,
}: {
  states: TCalendarSyncState[] | undefined;
  nameFor: (trainerId: string) => string;
}) {
  const { t } = useTranslation();
  if (!states?.length) return null;
  return (
    <ul className="mt-1 flex flex-col gap-0.5">
      {states.map((state) => {
        const known = Object.hasOwn(TONE, state.state) ? state.state : "blocked";
        const status = t(`workshop_planner.sessions.sync.state.${known}`);
        const name = nameFor(state.trainer_id);
        const reasonCode = state.state === "blocked" ? state.last_error_code : undefined;
        return (
          <li key={state.trainer_id} className={`text-11 ${TONE[known]}`}>
            {reasonCode && REASONS.has(reasonCode)
              ? t("workshop_planner.sessions.sync.line_with_reason", {
                  name,
                  status,
                  reason: t(`workshop_planner.sessions.sync.reason.${reasonCode}`),
                })
              : t("workshop_planner.sessions.sync.line", { name, status })}
          </li>
        );
      })}
    </ul>
  );
}
