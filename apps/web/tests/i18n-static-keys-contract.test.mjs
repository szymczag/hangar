// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * A `t("key")` whose key is in no locale shows the key itself, and one that
 * leaves out a variable its message needs shows the raw `{count, plural, ...}`
 * source. Neither fails a type check, and sync-check only compares the locales
 * with each other. This reads the keys in the apps and packages and holds them
 * to the English files: literal ones, those in constants, and those put
 * together in the code, which are listed in DYNAMIC_KEYS.
 */

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = new URL("../../../", import.meta.url);
const read = (relative) => readFileSync(new URL(relative, root), "utf8");

const messages = new Map();
/** Every object in the files, e.g. "workspace_settings.settings". */
const branches = new Set();
const collect = (node, prefix) => {
  for (const [name, value] of Object.entries(node)) {
    if (typeof value === "string") messages.set(prefix + name, value);
    else {
      branches.add(prefix + name);
      collect(value, `${prefix}${name}.`);
    }
  }
};
const LOCALE = "packages/i18n/src/locales/en/";
for (const file of readdirSync(new URL(LOCALE, root))) collect(JSON.parse(read(LOCALE + file)), "");

const sources = execFileSync("git", ["ls-files", "apps/web", "apps/space", "apps/admin", "packages"], {
  cwd: fileURLToPath(root),
  encoding: "utf8",
  maxBuffer: 64 * 1024 * 1024,
})
  .split("\n")
  .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file));
/** Every match of a pattern with one group, as { file, key }. */
const find = (pattern) =>
  sources.flatMap((file) => [...read(file).matchAll(pattern)].map(([, key]) => ({ file, key })));
const unresolved = (found) => found.filter(({ key }) => !messages.has(key)).map(({ file, key }) => `${file}: ${key}`);

/** Every `t("key")` and `t("key", ...)`, with whether it passes anything after the key. */
const calls = sources.flatMap((file) =>
  [...read(file).matchAll(/\bt\(\s*"([^"\n]+)"\s*(,?)/g)].map(([, key, comma]) => ({ file, key, bare: !comma }))
);

test("the scan finds the static translation calls", () => {
  assert.ok(calls.length > 1000, `found only ${calls.length}`);
});

test("every static translation key exists in English", () => {
  const missing = calls.filter(({ key }) => !messages.has(key)).map(({ file, key }) => `${file}: ${key}`);
  assert.deepEqual(missing, []);
});

test("no message with variables is rendered without them", () => {
  const bare = calls
    .filter(({ key, bare: isBare }) => isBare && /\{\s*\w+\s*[,}]/.test(messages.get(key) ?? ""))
    .map(({ file, key }) => `${file}: ${key}`);
  assert.deepEqual(bare, []);
});

test("every key given to Trans exists in English", () => {
  const keys = find(/\bi18nKey="([^"\n]+)"/g);
  assert.ok(keys.length > 0, "the scan finds no Trans");
  assert.deepEqual(unresolved(keys), []);
});

/** Keys that constants name but no locale has. Each needs a reason. */
const KNOWN_MISSING = new Map([
  // The theme names are English text, not keys: a known bug, they are not translated yet.
  ...["System preference", "Light", "Dark", "Light high contrast", "Dark high contrast", "Custom theme"].map((name) => [
    name,
    "packages/constants/src/themes.ts",
  ]),
  // Nothing renders these.
  ...["modern", "horizon", "earthen"].map((name) => [
    `dashboards.widget.color_palettes.${name}`,
    "packages/constants/src/chart.ts",
  ]),
  ...["github.title", "github.description", "jira.title", "jira.description"].map((name) => [
    `importer.${name}`,
    "packages/constants/src/workspace.ts",
  ]),
  ["date_filters.1_month_ago", "packages/constants/src/filter.ts"],
  ["Private", "packages/constants/src/project.ts"],
  ["Public", "packages/constants/src/project.ts"],
]);

test("every key held in a constant exists in English", () => {
  const keys = find(
    /\b(?:i18n_\w+|i18nTitle|labelKey|\w*TranslationKey|\w*I18nKey)\s*[:=]\s*(?:\(\) => )?["`]([^"`$\n]+)["`]/g
  );
  assert.ok(keys.length > 300, `found only ${keys.length}`);
  assert.deepEqual(unresolved(keys.filter(({ file, key }) => KNOWN_MISSING.get(key) !== file)), []);
});

/** Dotted strings that begin like a key and are not one. */
const NOT_KEYS = new Set(["common.ts", "workspace.settings", "toast.data.variant", "toast.data.actions"]);

// Covers what the patterns above cannot: t(open ? "a.b" : "a.c"), lookup tables, a key in a variable.
test("every string that looks like a key is one", () => {
  const roots = new Set([...branches].map((branch) => branch.split(".")[0]));
  const keys = find(/["`](\w+(?:\.\w+)+)["`]/g).filter(
    ({ key }) => roots.has(key.split(".")[0]) && !branches.has(key) && !NOT_KEYS.has(key)
  );
  // The dialog's own shorthand, which DYNAMIC_KEYS resolves.
  const shorthand = "apps/web/components/core/modals/change-email-modal.tsx";
  assert.deepEqual(unresolved(keys.filter(({ file, key }) => file !== shorthand || !key.startsWith("form."))), []);
});

const STATE_GROUPS = ["backlog", "unstarted", "started", "completed", "cancelled"];
const ASSIGNEE_MODES = ["unassigned", "workshop_trainer", "role", "fixed"];

/**
 * The keys the code puts together, by the template that does it, with every
 * value its slot takes. A new template needs a line here.
 */
const DYNAMIC_KEYS = {
  "greeting_${greeting}": ["morning", "afternoon", "evening"],
  "${featureItem.key}_description": ["cycles", "modules", "views", "pages", "intake"],
  "issue.priority.${issue.priority}": ["urgent", "high", "medium", "low"],
  'activity_feed.${issue ? "profile" : "work_item"}.${sentence}': [
    "profile.worklog_added",
    "profile.worklog_updated",
    "profile.worklog_removed",
    "work_item.worklog_added",
    "work_item.worklog_updated",
    "work_item.worklog_removed",
  ],
  "account_settings.profile.change_email_modal.${path}": find(/\bchangeEmailT\("([^"\n]+)"\)/g).map(({ key }) => key),
  "profile.empty_state.${profileViewId.toString()}.title": ["activity", "assigned", "created", "subscribed"],
  "profile.empty_state.${profileViewId.toString()}.description": ["activity", "assigned", "created", "subscribed"],
  "project_cycles.progress_chart.current_${plotType}": ["work_items", "points"],
  "project_cycles.progress_chart.ideal_${plotType}": ["work_items", "points"],
  "project_invitation.${refusal}_title": ["former_member", "not_allowed"],
  "project_invitation.${refusal}_description": ["former_member", "not_allowed"],
  "workspace_projects.state.${group}": STATE_GROUPS,
  'workspace_projects.state.${group.key.replace("_issues", "")}': STATE_GROUPS,
  "workshop_checklist.${key}": ["added", "created"],
  "workshop_planner.editor.interval_${field}": ["start", "end"],
  "workshop_planner.format.availability.${status}": [
    "fresh",
    "stale",
    "reauthentication_required",
    "rate_limited",
    "provider_unavailable",
  ],
  "workshop_planner.format.connection.${status}": [
    "connected",
    "not_connected",
    "no_calendars_selected",
    "reauthorization_required",
    "revoked",
    "not_configured",
    "consent_required",
  ],
  "workshop_planner.imports.columns.${column}": ["training", "trainer", "when", "length", "response"],
  "workshop_planner.imports.skip_reasons.${row.reason}": [
    "already_imported",
    "already_linked",
    "no_longer_active",
    "trainer_not_in_project",
    "workshops_not_enabled",
  ],
  "workshop_planner.notification.${event}": ["tasks_assigned", "due_dates_changed"],
  "workshop_planner.reports.table.columns.${column}": [
    "trainer",
    "workshops",
    "sessions",
    "delivered",
    "buffer",
    "external_confirmed",
    "external_pending",
  ],
  "workshop_planner.sessions.save_failed.${key}": [
    "same_trainer_twice",
    "double_booked",
    "not_workshop",
    "no_trainer",
    "inactive_assignee",
    "session_count",
    "invalid_range",
    "too_long",
    "invalid_buffer",
    "session_no_trainer",
    "trainer_not_assignee",
    "stale",
  ],
  "workshop_planner.sessions.sync.reason.${reasonCode}": ["trainer_not_connected", "writer_changed", "rule_removed"],
  "workshop_planner.sessions.sync.state.${known}": ["synced", "pending", "failed", "blocked_no_writer", "blocked"],
  "workshop_planner.team.event_links.status.${event.status}": ["confirmed", "pending"],
  "workshop_planner.team.timeline.conflict_kinds.${conflict.kind}": [
    "google_overlap",
    "outside_working_hours",
    "workshop_overlap",
  ],
  "workshop_planner.team.workload.columns.${column}": [
    "trainer",
    "workshops",
    "sessions",
    "delivery",
    "buffer",
    "reservations",
    "google_training",
    "pending_invitations",
  ],
  "workshop_planner.templates.${label}": ["assigned_to", "person", "role", "offset_days", "offset_direction"],
  "workshop_planner.templates.assignee_mode.${mode}": ASSIGNEE_MODES,
  "workshop_planner.templates.assignee_mode.${item.assignee_mode}": ASSIGNEE_MODES,
  "workshop_planner.templates.offset_${direction}": ["same_day", "before", "after"],
};

/** Templates whose keys are checked elsewhere. */
const DYNAMIC_ELSEWHERE = new Set([
  // Whole keys, which the string check above reads.
  '${isEpic ? "epic.new" : "issue.new"}',
  "${getDescriptionPlaceholderI18n(isFocused, description)}",
  // activity-sentences.test.tsx and the tests of the notification card render these sentences.
  'activity_feed.${showIssue ? "profile" : "work_item"}.${name}',
  "activity_feed.notification.${contentDetails.sentence}",
]);

test("every template that makes a key is listed", () => {
  const templates = new Set(
    find(/(?:\bt\(|\bi18nKey=\{|\breturn \{ key:)\s*`([^`]*\$\{[^`]*)`/g).map(({ key }) => key)
  );
  assert.deepEqual(
    [...templates].filter((key) => !DYNAMIC_ELSEWHERE.has(key)).toSorted(),
    Object.keys(DYNAMIC_KEYS).toSorted()
  );
});

test("every key made from a template exists in English", () => {
  const missing = Object.entries(DYNAMIC_KEYS).flatMap(([template, values]) => {
    assert.ok(values.length > 0, `${template} has no values`);
    return values.map((value) => template.replace(/\$\{.*\}/, value)).filter((key) => !messages.has(key));
  });
  assert.deepEqual(missing, []);
});
