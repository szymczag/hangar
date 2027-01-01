// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * "Work item" and "epic" are translated in every locale, so a screen that
 * writes them in English shows two languages at once. This parses the web app
 * and the public board and fails when JSX text, or a literal used as a label,
 * title, message, placeholder or similar, contains one of them.
 *
 * Put the text in packages/i18n/src/locales and render it with t(). Constants
 * outside React hold the key and are translated where they are rendered.
 */

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { fileURLToPath } from "node:url";

const ts = createRequire(new URL("../package.json", import.meta.url))("typescript");
const root = new URL("../../../", import.meta.url);

/** Files and directories whose texts may stay in English, and why. */
const ALLOWED = [
  // Activity feed and notification sentences, translated separately.
  "apps/web/components/common/activity/",
  "apps/web/components/core/activity.tsx",
  "apps/web/components/issues/issue-detail/issue-activity/activity/actions/",
  "apps/web/components/workspace-notifications/sidebar/notification-card/content.tsx",
  // Meta tags, which are not translated.
  "apps/space/app/root.tsx",
  "apps/web/app/root.tsx",
  // Rendered nowhere.
  "apps/web/components/issues/issue-detail/relation-select.tsx",
  "apps/web/components/issues/layout-quick-actions.tsx",
  "apps/web/components/project-states/state-delete-modal.tsx",
  "apps/web/components/project/settings/features-list.tsx",
  "apps/web/components/relations/index.tsx",
];

const TERM = /\b(?:work[ -]items?|epics?)\b/i;
/** Translation keys, enum values and paths, as opposed to text. */
const IDENTIFIER = /^[a-z0-9_]*(?:[._/-][a-z0-9_]+)*$/;
const TEXT_PROPS =
  /^(?:label|title|heading|message|description|content|placeholder|aria-label|ariaLabel|tooltip\w*|\w+(?:Label|Title|Text|Message|Description|Placeholder))$/;

const nameOf = (node) => (ts.isStringLiteralLike(node) ? node.text : node.getText());

/** Whether a literal ends up as JSX content or as the value of a text prop. */
const isRendered = (node) => {
  let child = node;
  let { parent } = node;
  while (parent) {
    if (ts.isJsxAttribute(parent) || ts.isPropertyAssignment(parent)) return TEXT_PROPS.test(nameOf(parent.name));
    if (ts.isJsxExpression(parent)) {
      if (!ts.isJsxAttribute(parent.parent)) return true;
    } else if (ts.isConditionalExpression(parent)) {
      if (parent.condition === child) return false;
    } else if (ts.isBinaryExpression(parent)) {
      const operator = parent.operatorToken.kind;
      const passesValue =
        operator === ts.SyntaxKind.PlusToken ||
        operator === ts.SyntaxKind.BarBarToken ||
        operator === ts.SyntaxKind.QuestionQuestionToken ||
        (operator === ts.SyntaxKind.AmpersandAmpersandToken && parent.right === child);
      if (!passesValue) return false;
    } else if (
      !(ts.isParenthesizedExpression(parent) || ts.isTemplateSpan(parent) || ts.isTemplateExpression(parent))
    ) {
      return false;
    }
    child = parent;
    parent = parent.parent;
  }
  return false;
};

const findTexts = (file, source) => {
  const tree = ts.createSourceFile(
    file,
    source,
    ts.ScriptTarget.Latest,
    true,
    file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  );
  const found = [];
  const visit = (node) => {
    const isText =
      ts.isJsxText(node) ||
      ((ts.isStringLiteralLike(node) || ts.isTemplateHead(node) || ts.isTemplateMiddleOrTemplateTail(node)) &&
        !IDENTIFIER.test(node.text) &&
        isRendered(node));
    if (isText && TERM.test(node.text)) {
      const { line } = tree.getLineAndCharacterOfPosition(node.getStart());
      found.push(`${file}:${line + 1}: ${node.text.replace(/\s+/g, " ").trim()}`);
    }
    ts.forEachChild(node, visit);
  };
  visit(tree);
  return found;
};

test("the scan tells rendered English from keys, comparisons and logs", () => {
  const texts = [
    `<p>No work items yet</p>`,
    `<p>{count > 1 ? "Work items" : "one"}</p>`,
    `<Row label="Epic" />`,
    `<Row title={isEpic ? "a" : \`Delete work item \${name}\`} />`,
    `setToast({ message: "Work item updated" })`,
  ];
  for (const text of texts) assert.equal(findTexts("sample.tsx", text).length, 1, text);

  const others = [
    `<p>{t("common.work_items")}</p>`,
    `<Row label={t("epic.label")} icon="epic" />`,
    `<p>{type === "Epic" ? a : b}</p>`,
    `console.error("Failed to load work items")`,
    `<Row href={\`/work-items/\${id}\`} />`,
  ];
  for (const other of others) assert.deepEqual(findTexts("sample.tsx", other), [], other);
});

test("no screen writes work item or epic in English", () => {
  const files = execFileSync("git", ["ls-files", "apps/web", "apps/space", "packages/blocks", "packages/constants"], {
    cwd: fileURLToPath(root),
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  })
    .split("\n")
    .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$|release-notes\.generated/.test(file))
    .filter((file) => !ALLOWED.some((allowed) => file.startsWith(allowed)));
  assert.ok(files.length > 1000, `found only ${files.length} files`);

  const texts = files.flatMap((file) => {
    const source = readFileSync(new URL(file, root), "utf8");
    return TERM.test(source) ? findTexts(file, source) : [];
  });
  assert.deepEqual(texts, []);
});
