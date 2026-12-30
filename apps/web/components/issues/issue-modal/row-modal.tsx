/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect } from "react";
import { observable, runInAction } from "mobx";
import { observer } from "mobx-react";
import { usePathname } from "next/navigation";
// local imports
import type { IssuesModalProps } from "./modal";
import { CreateUpdateIssueModal } from "./modal";

type TOpenModal = {
  props: IssuesModalProps;
  /** The work item whose menu opened it. */
  issueId: string | undefined;
};

const openModal = observable.box<TOpenModal | undefined>(undefined, { deep: false });

/** Where the focus goes when the menu that had it is gone with its row: the row in its new place, or the page. */
const focusRow = (issueId: string | undefined) => {
  if (document.activeElement && document.activeElement !== document.body) return;
  // The link of the row, which on a board is inside the element with the id.
  document.querySelector<HTMLElement>(`a#issue-${issueId}, #issue-${issueId} a`)?.focus({ preventScroll: true });
  if (document.activeElement !== document.body) return;
  const page = [...document.querySelectorAll("main")].at(-1);
  if (!page) return;
  page.tabIndex = -1;
  page.focus({ preventScroll: true });
};

const close = (modal: TOpenModal) => {
  // A save that goes on after its dialog was closed must not close the next one.
  if (openModal.get() !== modal) return;
  runInAction(() => openModal.set(undefined));
  modal.props.onClose();
};

/**
 * Fork (see FORK.md): the edit and copy dialog of a work item's menu, in place of `CreateUpdateIssueModal`.
 * A save can move the row out of its list or group, and everything drawn inside the row goes with it. So this
 * draws nothing: it hands the dialog to `RowIssueModalHost`, where it stays until it is closed.
 */
export function RowIssueModal(props: IssuesModalProps) {
  const { isOpen, data } = props;

  useEffect(() => {
    if (isOpen) runInAction(() => openModal.set({ props, issueId: data?.id ?? data?.sourceIssueId }));
    // Only opening counts: the dialog keeps what it was opened with, whatever happens to the row.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  return null;
}

/** The dialog the menus of all work items share. Leaving the page closes it: its stores are those of the page. */
export const RowIssueModalHost = observer(function RowIssueModalHost() {
  const pathname = usePathname();
  const modal = openModal.get();

  useEffect(
    () => () => {
      const left = openModal.get();
      if (left) close(left);
    },
    [pathname]
  );

  if (!modal) return null;
  return (
    <CreateUpdateIssueModal
      {...modal.props}
      onClose={() => {
        close(modal);
        // After the dialog has given the focus back, if it could.
        setTimeout(() => focusRow(modal.issueId));
      }}
    />
  );
});
