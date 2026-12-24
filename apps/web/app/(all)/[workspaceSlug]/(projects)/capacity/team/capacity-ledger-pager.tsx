/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Dispatch, SetStateAction } from "react";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";

type Props = {
  trainerCursor: string | undefined;
  setTrainerCursor: (cursor: string | undefined) => void;
  cursorHistory: Array<string | undefined>;
  setCursorHistory: Dispatch<SetStateAction<Array<string | undefined>>>;
  nextCursor: string | null | undefined;
};

/**
 * Previous and next pages of trainers. The cursors already visited are kept
 * as a stack, because the API only hands out the next one.
 */
export function TrainerPager({ trainerCursor, setTrainerCursor, cursorHistory, setCursorHistory, nextCursor }: Props) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center justify-end gap-2 border-t border-subtle px-5 py-3">
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        disabled={cursorHistory.length === 0}
        onClick={() => {
          setTrainerCursor(cursorHistory[cursorHistory.length - 1]);
          setCursorHistory((current) => current.slice(0, -1));
        }}
        label={t("workshop_planner.team.ledger.previous_trainers")}
      />
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        disabled={!nextCursor}
        onClick={() => {
          setCursorHistory((current) => [...current, trainerCursor]);
          setTrainerCursor(nextCursor ?? undefined);
        }}
        label={t("workshop_planner.team.ledger.next_trainers")}
      />
    </div>
  );
}
