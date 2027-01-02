// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * A plural that lacks a form its language needs shows the wrong word ("5 день"),
 * and a renamed variable or tag shows its source. sync-check only compares which
 * keys exist. This parses every message and holds it to the plural forms of its
 * language, listed in .claude/skills/translate/SKILL.md, and to the variables and
 * tags of the English text.
 */

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { parse, TYPE } from "@formatjs/icu-messageformat-parser";

const LOCALES = new URL("../../../packages/i18n/src/locales/", import.meta.url);

const SLAVIC = ["few", "many", "one", "other"];
const ROMANCE = ["many", "one", "other"];
const DEFAULT = ["one", "other"];
/** The forms of every language that needs more than DEFAULT, in alphabetical order. */
const PLURAL_FORMS = {
  cs: SLAVIC,
  pl: SLAVIC,
  ru: SLAVIC,
  sk: SLAVIC,
  ua: SLAVIC,
  fr: ROMANCE,
  it: ROMANCE,
  "pt-BR": ROMANCE,
  ro: ["few", "one", "other"],
};

/** The variables of a message and the forms of each of its plurals. */
const inspect = (text) => {
  const variables = new Set();
  const plurals = [];
  const visit = (nodes) => {
    for (const node of nodes) {
      if (![TYPE.literal, TYPE.pound, TYPE.tag].includes(node.type)) variables.add(node.value);
      // "=1" is an exact number, which any language may add
      if (node.type === TYPE.plural) plurals.push(Object.keys(node.options).filter((form) => !form.startsWith("=")));
      if (node.children) visit(node.children);
      for (const option of Object.values(node.options ?? {})) visit(option.value);
    }
  };
  visit(parse(text));
  // Read from the text: the parser leaves self-closing tags, such as <value/>, in the literals.
  const tags = new Set(text.match(/<[^<>]+>/g));
  return { variables: [...variables].toSorted(), tags: [...tags].toSorted(), plurals };
};

const readLocale = (locale) => {
  const messages = new Map();
  const collect = (node, prefix) => {
    for (const [name, value] of Object.entries(node)) {
      if (typeof value === "string") messages.set(prefix + name, inspect(value));
      else collect(value, `${prefix}${name}.`);
    }
  };
  for (const file of readdirSync(new URL(`${locale}/`, LOCALES)))
    collect(JSON.parse(readFileSync(new URL(`${locale}/${file}`, LOCALES), "utf8")), "");
  return messages;
};

const english = readLocale("en");

for (const locale of readdirSync(LOCALES)) {
  const messages = [...readLocale(locale)];

  test(`${locale}: every plural has the forms of the language and no other`, () => {
    const expected = PLURAL_FORMS[locale] ?? DEFAULT;
    const wrong = messages.flatMap(([key, { plurals }]) =>
      plurals.filter((forms) => forms.toSorted().join() !== expected.join()).map((forms) => `${key}: ${forms}`)
    );
    assert.ok(messages.some(([, { plurals }]) => plurals.length > 0));
    assert.deepEqual(wrong, []);
  });

  test(`${locale}: every message has the variables and tags of the English one`, () => {
    // A key missing on either side is sync-check's to report
    const wrong = messages
      .filter(([key]) => english.has(key))
      .flatMap(([key, message]) =>
        ["variables", "tags"]
          .filter((part) => message[part].join() !== english.get(key)[part].join())
          .map((part) => `${key}: ${part} [${message[part]}] instead of [${english.get(key)[part]}]`)
      );
    assert.deepEqual(wrong, []);
  });
}
