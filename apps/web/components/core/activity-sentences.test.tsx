/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
// @vitest-environment jsdom

import type { ReactNode } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { initPromise, setLanguage } from "@plane/i18n";
import type { IIssueActivity, TNotification } from "@plane/types";
import { IssueActivityItem } from "@/components/issues/issue-detail/issue-activity/activity/activity-list";
import { NotificationContent } from "@/components/workspace-notifications/sidebar/notification-card/content";
import { ActivityMessage } from "./activity";

const state = vi.hoisted(() => ({ activity: {} as Record<string, unknown> }));

vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({ activity: { getActivityById: () => state.activity }, comment: {} }),
}));
vi.mock("@/components/issues/issue-detail/issue-activity/activity/actions/helpers/activity-block", () => ({
  IssueActivityBlockComponent: ({ children }: { children: ReactNode }) => <p>{children}</p>,
}));
vi.mock("@/components/editor/lite-text", () => ({ LiteTextEditor: () => null }));
vi.mock("@/hooks/store/use-label", () => ({
  useLabel: () => ({ getLabelById: () => undefined, workspaceLabels: [], fetchWorkspaceLabels: () => undefined }),
}));
vi.mock("@/hooks/use-platform-os", () => ({ usePlatformOS: () => ({ isMobile: false }) }));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme" }) }));

/** Field, verb, old value, new value, then the sentence in English and in Polish. */
type Row = [string | null, string, string | null, string | null, string, string];

const WORK_ITEM_FEED: Row[] = [
  ["assignees", "updated", "", "Ada", "added a new assignee Ada.", "przypisuje osobę Ada."],
  ["assignees", "updated", "Ada", "", "removed the assignee Ada.", "usuwa przypisanie osoby Ada."],
  ["archived_at", "updated", null, "archive", "archived the work item.", "archiwizuje element pracy."],
  ["archived_at", "updated", "archive", "restore", "restored the work item.", "przywraca element pracy."],
  ["attachment", "created", null, "x", "uploaded a new attachment.", "dodaje załącznik."],
  ["attachment", "deleted", null, null, "removed an attachment.", "usuwa załącznik."],
  ["description", "updated", "", "x", "updated the description.", "zmienia opis."],
  ["estimate_point", "updated", null, "5", "set the estimate point to 5.", "ustawia oszacowanie 5."],
  ["estimate_point", "removed", null, null, "removed the estimate point.", "usuwa oszacowanie."],
  ["estimate_points", "removed", "3", null, "removed the estimate point 3.", "usuwa oszacowanie 3."],
  [null, "created", null, null, "created the work item.", "tworzy element pracy."],
  [null, "deleted", null, null, "deleted a work item.", "usuwa element pracy."],
  ["labels", "updated", "", "Bug", "added a new label Bug", "dodaje etykietę Bug"],
  ["labels", "updated", "Bug", "", "removed the label Bug", "usuwa etykietę Bug"],
  ["link", "created", null, "https://example.com", "added link.", "dodaje link."],
  ["link", "updated", "https://example.com", "https://example.com/b", "updated the link.", "zmienia link."],
  ["link", "deleted", "https://example.com", "", "removed this link.", "usuwa link."],
  ["cycles", "created", "", "Q1", "added this work item to the cycle Q1", "dodaje ten element pracy do cyklu Q1"],
  ["cycles", "updated", "Q0", "Q1", "set the cycle to Q1", "zmienia cykl na Q1"],
  ["cycles", "deleted", "Q1", "", "removed the work item from the cycle Q1", "usuwa element pracy z cyklu Q1"],
  ["modules", "created", "", "Q1", "added this work item to the module Q1", "dodaje ten element pracy do modułu Q1"],
  ["modules", "updated", "Q0", "Q1", "set the module to Q1", "zmienia moduł na Q1"],
  ["modules", "deleted", "Q1", "", "removed the work item from the module Q1", "usuwa element pracy z modułu Q1"],
  ["name", "updated", "A", "B", "set the name to B.", "zmienia tytuł na B."],
  ["parent", "updated", "", "ABC-9", "set the parent to ABC-9.", "ustawia element nadrzędny ABC-9."],
  ["parent", "updated", "ABC-9", "", "removed the parent ABC-9.", "usuwa element nadrzędny ABC-9."],
  ["priority", "updated", "none", "urgent", "set the priority to urgent.", "ustawia priorytet: pilny."],
  ["priority", "updated", "urgent", "none", "set the priority to none.", "ustawia priorytet: brak."],
  [
    "relates_to",
    "updated",
    "",
    "ABC-9",
    "marked that this work item relates to ABC-9.",
    "oznacza ten element pracy jako powiązany z ABC-9.",
  ],
  ["relates_to", "deleted", "ABC-9", "", "removed the relation from ABC-9.", "usuwa powiązanie z ABC-9."],
  [
    "blocking",
    "updated",
    "",
    "ABC-9",
    "marked this work item is blocking work item ABC-9.",
    "oznacza ten element pracy jako blokujący ABC-9.",
  ],
  [
    "blocking",
    "deleted",
    "ABC-9",
    "",
    "removed the blocking work item ABC-9.",
    "usuwa relację blokowania elementu pracy ABC-9.",
  ],
  [
    "blocked_by",
    "updated",
    "",
    "ABC-9",
    "marked this work item is being blocked by ABC-9.",
    "oznacza ten element pracy jako zablokowany przez ABC-9.",
  ],
  [
    "blocked_by",
    "deleted",
    "ABC-9",
    "",
    "removed this work item being blocked by work item ABC-9.",
    "usuwa oznaczenie, że ten element pracy jest zablokowany przez ABC-9.",
  ],
  [
    "duplicate",
    "updated",
    "",
    "ABC-9",
    "marked this work item as duplicate of ABC-9.",
    "oznacza ten element pracy jako duplikat ABC-9.",
  ],
  [
    "duplicate",
    "deleted",
    "ABC-9",
    "",
    "removed this work item as a duplicate of ABC-9.",
    "usuwa oznaczenie, że ten element pracy jest duplikatem ABC-9.",
  ],
  ["state", "updated", "Todo", "Done", "set the state to Done.", "zmienia stan na Done."],
  [
    "start_date",
    "updated",
    "",
    "2027-01-31",
    "set the start date to Jan 31, 2027.",
    "ustawia datę rozpoczęcia 31 sty 2027.",
  ],
  ["start_date", "updated", "2027-01-31", "", "removed the start date.", "usuwa datę rozpoczęcia."],
  ["target_date", "updated", "", "2027-01-31", "set the due date to Jan 31, 2027.", "ustawia termin 31 sty 2027."],
  ["target_date", "updated", "2027-01-31", "", "removed the due date.", "usuwa termin."],
  [
    "intake",
    "-1",
    "Pending",
    "Rejected",
    "declined this work item from intake.",
    "odrzuca ten element pracy ze Zgłoszeń.",
  ],
  ["intake", "0", "Pending", "Snoozed", "snoozed this work item.", "odkłada ten element pracy."],
  [
    "intake",
    "1",
    "Pending",
    "Accepted",
    "accepted this work item from intake.",
    "akceptuje ten element pracy ze Zgłoszeń.",
  ],
  [
    "intake",
    "2",
    "Pending",
    "Duplicate",
    "declined this work item from intake by marking a duplicate work item.",
    "odrzuca ten element pracy ze Zgłoszeń jako duplikat innego elementu pracy.",
  ],
  ["intake", "-2", "Pending", "Pending", "updated intake work item status.", "zmienia status zgłoszenia."],
  ["workshop_schedule", "created", "", "S1", "scheduled the workshop: S1", "planuje warsztat: S1"],
  [
    "workshop_schedule",
    "updated",
    "S1",
    "S2",
    "rescheduled the workshop from S1 to S2",
    "zmienia termin warsztatu z S1 na S2",
  ],
  ["workshop_schedule", "deleted", "S1", "", "removed the workshop schedule (S1)", "usuwa termin warsztatu (S1)"],
  ["type", "updated", "Bug", "Task", "updated the type to Task.", "zmienia typ na Task."],
  ["type", "removed", "Bug", null, "removed the type.", "usuwa typ."],
];

const PROFILE_FEED: Row[] = [
  ["assignees", "updated", "", "Ada", "added a new assignee Ada to ABC-1 Title", "przypisuje osobę Ada do ABC-1 Title"],
  [
    "assignees",
    "updated",
    "Ada",
    "",
    "removed the assignee Ada from ABC-1 Title",
    "usuwa przypisanie osoby Ada z ABC-1 Title",
  ],
  ["archived_at", "updated", null, "archive", "archived ABC-1 Title", "archiwizuje ABC-1 Title"],
  ["archived_at", "updated", "archive", "restore", "restored ABC-1 Title", "przywraca ABC-1 Title"],
  ["attachment", "created", null, "x", "uploaded a new attachment to ABC-1 Title", "dodaje załącznik do ABC-1 Title"],
  ["attachment", "deleted", null, null, "removed an attachment from ABC-1 Title", "usuwa załącznik z ABC-1 Title"],
  ["description", "updated", "", "x", "updated the description of ABC-1 Title", "zmienia opis w ABC-1 Title"],
  [
    "estimate_point",
    "updated",
    null,
    "5",
    "set the estimate point to 5 for ABC-1 Title",
    "ustawia oszacowanie 5 dla ABC-1 Title",
  ],
  [
    "estimate_point",
    "removed",
    null,
    null,
    "removed the estimate point from ABC-1 Title",
    "usuwa oszacowanie z ABC-1 Title",
  ],
  [null, "created", null, null, "created ABC-1 Title", "tworzy ABC-1 Title"],
  [null, "deleted", null, null, "deleted ABC-1 Title", "usuwa ABC-1 Title"],
  ["issue", "deleted", null, null, "deleted ABC-1 Title", "usuwa ABC-1 Title"],
  ["issue", "converted", null, null, "converted ABC-1 Title to an epic", "przekształca ABC-1 Title w epik"],
  ["issue", "created", null, null, "created ABC-1 Title", "tworzy ABC-1 Title"],
  ["epic", "created", null, null, "created ABC-1 Title", "tworzy ABC-1 Title"],
  ["epic", "converted", null, null, "converted ABC-1 Title to a work item", "przekształca ABC-1 Title w element pracy"],
  ["epic", "deleted", null, null, "deleted ABC-1 Title", "usuwa ABC-1 Title"],
  ["labels", "updated", "", "Bug", "added a new label Bug to ABC-1 Title", "dodaje etykietę Bug do ABC-1 Title"],
  ["labels", "updated", "Bug", "", "removed the label Bug from ABC-1 Title", "usuwa etykietę Bug z ABC-1 Title"],
  ["link", "created", null, "https://example.com", "added this link to ABC-1 Title", "dodaje link do ABC-1 Title"],
  [
    "link",
    "updated",
    "https://example.com",
    "https://example.com/b",
    "updated the link in ABC-1 Title",
    "zmienia link w ABC-1 Title",
  ],
  ["link", "deleted", "https://example.com", "", "removed this link from ABC-1 Title", "usuwa link z ABC-1 Title"],
  ["cycles", "created", "", "Q1", "added ABC-1 Title to the cycle Q1", "dodaje ABC-1 Title do cyklu Q1"],
  ["cycles", "updated", "Q0", "Q1", "set the cycle to Q1", "zmienia cykl na Q1"],
  ["cycles", "deleted", "Q1", "", "removed ABC-1 Title from the cycle Q1", "usuwa ABC-1 Title z cyklu Q1"],
  ["modules", "created", "", "Q1", "added ABC-1 Title to the module Q1", "dodaje ABC-1 Title do modułu Q1"],
  ["modules", "updated", "Q0", "Q1", "set the module to Q1", "zmienia moduł na Q1"],
  ["modules", "deleted", "Q1", "", "removed ABC-1 Title from the module Q1", "usuwa ABC-1 Title z modułu Q1"],
  ["name", "updated", "A", "B", "set the title to B of ABC-1 Title", "zmienia tytuł na B w ABC-1 Title"],
  [
    "parent",
    "updated",
    "",
    "ABC-9",
    "set the parent to ABC-9 for ABC-1 Title",
    "ustawia element nadrzędny ABC-9 dla ABC-1 Title",
  ],
  [
    "parent",
    "updated",
    "ABC-9",
    "",
    "removed the parent ABC-9 from ABC-1 Title",
    "usuwa element nadrzędny ABC-9 z ABC-1 Title",
  ],
  [
    "priority",
    "updated",
    "none",
    "urgent",
    "set the priority to Urgent for ABC-1 Title",
    "ustawia priorytet dla ABC-1 Title: Pilny",
  ],
  [
    "priority",
    "updated",
    "urgent",
    "none",
    "set the priority to None for ABC-1 Title",
    "ustawia priorytet dla ABC-1 Title: Brak",
  ],
  [
    "relates_to",
    "updated",
    "",
    "ABC-9",
    "marked that ABC-1 Title relates to ABC-9.",
    "oznacza ABC-1 Title jako powiązany z ABC-9.",
  ],
  ["relates_to", "deleted", "ABC-9", "", "removed the relation from ABC-9.", "usuwa powiązanie z ABC-9."],
  [
    "blocking",
    "updated",
    "",
    "ABC-9",
    "marked ABC-1 Title is blocking work item ABC-9.",
    "oznacza ABC-1 Title jako blokujący ABC-9.",
  ],
  [
    "blocking",
    "deleted",
    "ABC-9",
    "",
    "removed the blocking work item ABC-9.",
    "usuwa relację blokowania elementu pracy ABC-9.",
  ],
  [
    "blocked_by",
    "updated",
    "",
    "ABC-9",
    "marked ABC-1 Title is being blocked by ABC-9.",
    "oznacza ABC-1 Title jako zablokowany przez ABC-9.",
  ],
  [
    "blocked_by",
    "deleted",
    "ABC-9",
    "",
    "removed ABC-1 Title being blocked by work item ABC-9.",
    "usuwa oznaczenie, że ABC-1 Title jest zablokowany przez ABC-9.",
  ],
  [
    "duplicate",
    "updated",
    "",
    "ABC-9",
    "marked ABC-1 Title as duplicate of ABC-9.",
    "oznacza ABC-1 Title jako duplikat ABC-9.",
  ],
  [
    "duplicate",
    "deleted",
    "ABC-9",
    "",
    "removed ABC-1 Title as a duplicate of ABC-9.",
    "usuwa oznaczenie, że ABC-1 Title jest duplikatem ABC-9.",
  ],
  ["state", "updated", "Todo", "Done", "set the state to Done for ABC-1 Title", "zmienia stan na Done dla ABC-1 Title"],
  [
    "start_date",
    "updated",
    "",
    "2027-01-31",
    "set the start date to Jan 31, 2027 for ABC-1 Title",
    "ustawia datę rozpoczęcia 31 sty 2027 dla ABC-1 Title",
  ],
  [
    "start_date",
    "updated",
    "2027-01-31",
    "",
    "removed the start date from ABC-1 Title",
    "usuwa datę rozpoczęcia z ABC-1 Title",
  ],
  [
    "target_date",
    "updated",
    "",
    "2027-01-31",
    "set the due date to Jan 31, 2027 for ABC-1 Title",
    "ustawia termin 31 sty 2027 dla ABC-1 Title",
  ],
  ["target_date", "updated", "2027-01-31", "", "removed the due date from ABC-1 Title", "usuwa termin z ABC-1 Title"],
  ["inbox", "-1", "Pending", "Rejected", "declined work item ABC-1 Title", "odrzuca ABC-1 Title ze Zgłoszeń"],
  ["inbox", "0", "Pending", "Snoozed", "snoozed work item ABC-1 Title", "odkłada ABC-1 Title"],
  ["inbox", "1", "Pending", "Accepted", "accepted work item ABC-1 Title", "akceptuje ABC-1 Title ze Zgłoszeń"],
  [
    "inbox",
    "2",
    "Pending",
    "Duplicate",
    "declined work item ABC-1 Title from intake by marking a duplicate work item.",
    "odrzuca ABC-1 Title ze Zgłoszeń jako duplikat innego elementu pracy.",
  ],
  [
    "inbox",
    "-2",
    "Pending",
    "Pending",
    "updated intake work item status. ABC-1 Title",
    "zmienia status zgłoszenia: ABC-1 Title",
  ],
  ["intake", "-1", "Pending", "Rejected", "declined work item ABC-1 Title", "odrzuca ABC-1 Title ze Zgłoszeń"],
  ["intake", "0", "Pending", "Snoozed", "snoozed work item ABC-1 Title", "odkłada ABC-1 Title"],
  ["intake", "1", "Pending", "Accepted", "accepted work item ABC-1 Title", "akceptuje ABC-1 Title ze Zgłoszeń"],
  [
    "intake",
    "2",
    "Pending",
    "Duplicate",
    "declined work item ABC-1 Title from intake by marking a duplicate work item.",
    "odrzuca ABC-1 Title ze Zgłoszeń jako duplikat innego elementu pracy.",
  ],
  [
    "intake",
    "-2",
    "Pending",
    "Pending",
    "updated intake work item status. ABC-1 Title",
    "zmienia status zgłoszenia: ABC-1 Title",
  ],
  [
    "estimate_points",
    "updated",
    null,
    "8",
    "set the estimate point to 8 for ABC-1 Title",
    "ustawia oszacowanie 8 dla ABC-1 Title",
  ],
  [
    "estimate_points",
    "removed",
    "8",
    null,
    "removed the estimate point from ABC-1 Title",
    "usuwa oszacowanie z ABC-1 Title",
  ],
  [
    "estimate_categories",
    "updated",
    null,
    "Large",
    "set the estimate point to Large for ABC-1 Title",
    "ustawia oszacowanie Large dla ABC-1 Title",
  ],
  [
    "estimate_categories",
    "removed",
    "Large",
    null,
    "removed the estimate point from ABC-1 Title",
    "usuwa oszacowanie z ABC-1 Title",
  ],
  [
    "estimate_time",
    "updated",
    null,
    "90",
    "set the estimate point to 1h 30m for ABC-1 Title",
    "ustawia oszacowanie 1h 30m dla ABC-1 Title",
  ],
  [
    "estimate_time",
    "removed",
    "90",
    null,
    "removed the estimate point from ABC-1 Title",
    "usuwa oszacowanie z ABC-1 Title",
  ],
  ["type", "updated", "Bug", "Task", "updated the type to Task for ABC-1 Title", "zmienia typ na Task w ABC-1 Title"],
  ["type", "removed", "Bug", null, "removed the type from ABC-1 Title", "usuwa typ z ABC-1 Title"],
  ["worklog", "created", null, "45m", "logged 45m on ABC-1 Title", "rejestruje 45m – ABC-1 Title"],
  [
    "worklog",
    "updated",
    "30m",
    "45m",
    "updated logged time from 30m to 45m on ABC-1 Title",
    "zmienia zarejestrowany czas z 30m na 45m – ABC-1 Title",
  ],
  [
    "worklog",
    "deleted",
    "45m",
    null,
    "removed logged time 45m on ABC-1 Title",
    "usuwa zarejestrowany czas 45m – ABC-1 Title",
  ],
  [
    "workshop_schedule",
    "created",
    "",
    "S1",
    "scheduled the workshop: S1 on ABC-1 Title",
    "planuje warsztat: S1 – ABC-1 Title",
  ],
  [
    "workshop_schedule",
    "updated",
    "S1",
    "S2",
    "rescheduled the workshop from S1 to S2 on ABC-1 Title",
    "zmienia termin warsztatu z S1 na S2 – ABC-1 Title",
  ],
  [
    "workshop_schedule",
    "deleted",
    "S1",
    "",
    "removed the workshop schedule (S1) on ABC-1 Title",
    "usuwa termin warsztatu (S1) – ABC-1 Title",
  ],
];

const NOTIFICATIONS: Row[] = [
  ["assignees", "updated", "", "Ada", "added assignee Ada.", "przypisuje osobę Ada."],
  ["assignees", "updated", "Ada", "", "removed assignee Ada.", "usuwa przypisanie osoby Ada."],
  ["archived_at", "updated", null, "archive", "archived the work item.", "archiwizuje element pracy."],
  ["archived_at", "updated", "archive", "restore", "restored the work item.", "przywraca element pracy."],
  ["attachment", "created", null, "x", "uploaded a new attachment.", "dodaje załącznik."],
  ["attachment", "deleted", "None", "None", "removed an attachment.", "usuwa załącznik."],
  ["description", "updated", "", "x", "updated description to x.", "zmienia opis na x."],
  [
    "None",
    "created",
    null,
    null,
    "created the work item and assigned it to you.",
    "tworzy element pracy i przypisuje go tobie.",
  ],
  ["labels", "updated", "", "Bug", "added label Bug.", "dodaje etykietę Bug."],
  ["labels", "updated", "Bug", "", "removed label Bug.", "usuwa etykietę Bug."],
  [
    "link",
    "created",
    null,
    "https://example.com",
    "added a link to https://example.com.",
    "dodaje link: https://example.com.",
  ],
  [
    "link",
    "updated",
    "https://example.com",
    "https://example.com/b",
    "updated link to https://example.com/b.",
    "zmienia link: https://example.com/b.",
  ],
  ["link", "deleted", "https://example.com", "", "removed a link.", "usuwa link."],
  ["name", "updated", "A", "B", "updated name to B.", "zmienia tytuł na B."],
  ["parent", "updated", "", "ABC-9", "added parent ABC-9.", "ustawia element nadrzędny ABC-9."],
  ["parent", "updated", "ABC-9", "", "removed parent ABC-9.", "usuwa element nadrzędny ABC-9."],
  ["priority", "updated", "none", "urgent", "updated priority to urgent.", "ustawia priorytet: pilny."],
  ["priority", "updated", "urgent", "none", "updated priority to none.", "ustawia priorytet: brak."],
  [
    "relates_to",
    "updated",
    "",
    "ABC-9",
    "marked that this work item relates to ABC-9.",
    "oznacza ten element pracy jako powiązany z ABC-9.",
  ],
  ["relates_to", "deleted", "ABC-9", "", "removed the relation from ABC-9.", "usuwa powiązanie z ABC-9."],
  [
    "blocking",
    "updated",
    "",
    "ABC-9",
    "marked this work item is blocking work item ABC-9.",
    "oznacza ten element pracy jako blokujący ABC-9.",
  ],
  [
    "blocking",
    "deleted",
    "ABC-9",
    "",
    "removed the blocking work item ABC-9.",
    "usuwa relację blokowania elementu pracy ABC-9.",
  ],
  [
    "blocked_by",
    "updated",
    "",
    "ABC-9",
    "marked this work item is being blocked by ABC-9.",
    "oznacza ten element pracy jako zablokowany przez ABC-9.",
  ],
  [
    "blocked_by",
    "deleted",
    "ABC-9",
    "",
    "removed this work item being blocked by work item ABC-9.",
    "usuwa oznaczenie, że ten element pracy jest zablokowany przez ABC-9.",
  ],
  [
    "duplicate",
    "updated",
    "",
    "ABC-9",
    "marked this work item as duplicate of ABC-9.",
    "oznacza ten element pracy jako duplikat ABC-9.",
  ],
  [
    "duplicate",
    "deleted",
    "ABC-9",
    "",
    "removed this work item as a duplicate of ABC-9.",
    "usuwa oznaczenie, że ten element pracy jest duplikatem ABC-9.",
  ],
  ["state", "updated", "Todo", "Done", "updated state to Done.", "zmienia stan na Done."],
  ["start_date", "updated", "", "2027-01-31", "set start date Jan 31, 2027.", "ustawia datę rozpoczęcia 31 sty 2027."],
  ["start_date", "updated", "2027-01-31", "", "removed the start date.", "usuwa datę rozpoczęcia."],
  ["target_date", "updated", "", "2027-01-31", "set due date Jan 31, 2027.", "ustawia termin 31 sty 2027."],
  ["target_date", "updated", "2027-01-31", "", "removed the due date.", "usuwa termin."],
  [
    "intake",
    "-1",
    "Pending",
    "Rejected",
    "declined this work item from intake.",
    "odrzuca ten element pracy ze Zgłoszeń.",
  ],
  ["intake", "0", "Pending", "Snoozed", "snoozed this work item.", "odkłada ten element pracy."],
  [
    "intake",
    "1",
    "Pending",
    "Accepted",
    "accepted this work item from intake.",
    "akceptuje ten element pracy ze Zgłoszeń.",
  ],
  [
    "intake",
    "2",
    "Pending",
    "Duplicate",
    "declined this work item from intake by marking a duplicate work item.",
    "odrzuca ten element pracy ze Zgłoszeń jako duplikat innego elementu pracy.",
  ],
  ["intake", "-2", "Pending", "Pending", "updated intake work item status.", "zmienia status zgłoszenia."],
  ["worklog", "created", null, "45m", "logged 45m.", "rejestruje 45m."],
  ["worklog", "updated", "30m", "45m", "updated logged time to 45m.", "zmienia wpis czasu pracy na 45m."],
  ["worklog", "deleted", "45m", null, "removed logged time.", "usuwa wpis czasu pracy."],
  ["workshop_schedule", "created", "", "S1", "scheduled the workshop: S1.", "planuje warsztat: S1."],
  ["workshop_schedule", "updated", "S1", "S2", "rescheduled the workshop to S2.", "zmienia termin warsztatu na S2."],
  ["workshop_schedule", "deleted", "S1", "", "removed the workshop schedule.", "usuwa termin warsztatu."],
  ["estimate_point", "updated", "None", "90", "updated estimate point to 90.", "ustawia oszacowanie 90."],
  ["estimate_point", "removed", "90", "None", "removed estimate point 90.", "usuwa oszacowanie 90."],
  ["estimate_points", "updated", "None", "90", "updated estimate points to 90.", "ustawia oszacowanie 90."],
  ["estimate_points", "removed", "90", "None", "removed estimate points 90.", "usuwa oszacowanie 90."],
  ["estimate_categories", "updated", "None", "90", "updated estimate categories to 90.", "ustawia oszacowanie 90."],
  ["estimate_categories", "removed", "90", "None", "removed estimate categories 90.", "usuwa oszacowanie 90."],
  ["estimate_time", "updated", "None", "90", "updated estimate time to 1h 30m.", "ustawia oszacowanie 1h 30m."],
  ["estimate_time", "removed", "90", "None", "removed estimate time 1h 30m.", "usuwa oszacowanie 1h 30m."],
  ["estimate_point", "removed", "None", "None", "removed the estimate point.", "usuwa oszacowanie."],
  [
    "duplicate",
    "created",
    "",
    "ABC-9",
    "marked this work item as duplicate of ABC-9.",
    "oznacza ten element pracy jako duplikat ABC-9.",
  ],
  ["type", "updated", "Bug", "Task", "updated type to Task.", "zmienia typ na Task."],
  ["type", "removed", "Bug", "None", "removed the type.", "usuwa typ."],
  ["comment", "created", "", "<p>hello</p>", "commented hello.", "komentuje: hello."],
  ["comment", "updated", "", "<p>hello</p>", "commented hello.", "komentuje: hello."],
  ["comment", "deleted", "", "None", "deleted a comment.", "usuwa komentarz."],
  [
    "description",
    "created",
    "None",
    "<p>see this</p>",
    "created the work item with the description see this.",
    "tworzy element pracy z opisem see this.",
  ],
  ["description", "created", "None", "<p></p>", "created the work item.", "tworzy element pracy."],
  ["description", "updated", "None", "<p></p>", "updated the description.", "zmienia opis."],
  ["priority", "updated", "high", "urgent", "updated priority to urgent.", "ustawia priorytet: pilny."],
];

const activityOf = ([field, verb, old_value, new_value]: Row, more = {}) => ({
  field,
  verb,
  old_value,
  new_value,
  project: "p",
  issue: "i",
  workspace_detail: { slug: "acme" },
  project_detail: { identifier: "ABC" },
  issue_detail: { sequence_id: 1, name: "Title" },
  ...more,
});

const renderWorkItemFeed = (row: Row, more = {}) => {
  state.activity = activityOf(row, more);
  return render(<IssueActivityItem activityId="a" ends={undefined} />).container;
};
const renderProfileFeed = (row: Row, more = {}) =>
  render(<ActivityMessage activity={activityOf(row, more) as unknown as IIssueActivity} showIssue />).container;
const renderNotification = (row: Row) => {
  const notification = {
    data: { issue_activity: activityOf(row) },
    triggered_by_details: { display_name: "" },
  } as unknown as TNotification;
  return render(<NotificationContent notification={notification} workspaceId="w" workspaceSlug="w" projectId="p" />)
    .container;
};
const textOf = (element: HTMLElement) => element.textContent?.replace(/\s+/g, " ").trim();

beforeAll(() => initPromise);
afterEach(cleanup);
afterAll(() => setLanguage("en"));

describe.each([
  ["en", 4],
  ["pl", 5],
] as const)("activity sentences in %s", (language, column) => {
  beforeAll(() => setLanguage(language));

  it.each(WORK_ITEM_FEED)("work item feed: %s %s, %s to %s", (...row) => {
    expect(textOf(renderWorkItemFeed(row))).toBe(row[column]);
  });
  it.each(PROFILE_FEED)("profile feed: %s %s, %s to %s", (...row) => {
    expect(textOf(renderProfileFeed(row))).toBe(row[column]);
  });
  it.each(NOTIFICATIONS)("notification: %s %s, %s to %s", (...row) => {
    expect(textOf(renderNotification(row))).toBe(row[column]);
  });
});

describe("the parts of a sentence", () => {
  const created: Row = [null, "created", null, null, "", ""];
  const href = (name: string) => screen.getByRole("link", { name }).getAttribute("href");

  it("links the work item, the person, the cycle and the URL", async () => {
    await setLanguage("pl");
    renderProfileFeed(["cycles", "created", "", "Q1", "", ""], { new_identifier: "c1" });
    expect(href("ABC-1 Title")).toBe("/acme/browse/ABC-1/");
    expect(href("Q1")).toBe("/acme/projects/p/cycles/c1");
    cleanup();
    renderWorkItemFeed(["assignees", "updated", "", "Ada", "", ""], { new_identifier: "u1" });
    expect(href("Ada")).toBe("/acme/profile/u1");
    cleanup();
    renderWorkItemFeed(["link", "created", null, "https://example.com", "", ""]);
    expect(href("link")).toBe("https://example.com");
  });

  it("names where a work item came from", async () => {
    const source = { source_data: { source: "EMAIL" } };
    await setLanguage("en");
    expect(textOf(renderWorkItemFeed(created, source))).toBe("created the work item via Email.");
    await setLanguage("pl");
    expect(textOf(renderWorkItemFeed(created, source))).toBe("tworzy element pracy (źródło: E-mail).");
  });

  it("names a deleted work item in the case the sentence needs", async () => {
    const label: Row = ["labels", "updated", "", "Bug", "", ""];
    const deleted = { issue: null, issue_detail: null };
    await setLanguage("en");
    expect(textOf(renderProfileFeed(label, deleted))).toBe("added a new label Bug to a work item");
    await setLanguage("pl");
    expect(textOf(renderProfileFeed(label, deleted))).toBe("dodaje etykietę Bug do elementu pracy");
  });

  it("shows markup and tags in a value as text", async () => {
    await setLanguage("en");
    const row: Row = ["name", "updated", "A", "<issue>{x}</issue> <b>B</b>", "", ""];
    expect(textOf(renderWorkItemFeed(row))).toBe("set the name to <issue>{x}</issue> <b>B</b>.");
  });
});
