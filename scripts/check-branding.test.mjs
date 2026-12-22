// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

import assert from "node:assert/strict";
import test from "node:test";

import { findViolationsInText } from "./check-branding.mjs";

test("rejects public Plane product and support references", () => {
  const violations = findViolationsInText(
    "apps/web/example.tsx",
    'const message = "Contact Plane at help@plane.so or github.com/makeplane/plane";'
  );

  assert.deepEqual([...new Set(violations.map(({ rule }) => rule))].toSorted(), [
    "plane-domain",
    "plane-email",
    "product-name",
    "upstream-repository",
  ]);
});

test("rejects the product named in lower case in sign-in copy", () => {
  for (const copy of [
    "Allow members to log in or sign up to plane with their GitLab accounts.",
    "Allow members to login or sign up to plane with their Gitea accounts.",
    "Welcome to plane",
  ]) {
    const violations = findViolationsInText("apps/admin/example.tsx", copy);
    assert.deepEqual(
      violations.map(({ rule }) => rule),
      ["product-name-lowercase"],
      copy
    );
  }
});

test("does not flag lower-case plane identifiers", () => {
  assert.deepEqual(
    findViolationsInText("apps/web/example.tsx", 'import { cn } from "@plane/utils"; const plane = usePlane();'),
    []
  );
});

test("accepts Hangar product copy", () => {
  assert.deepEqual(findViolationsInText("apps/web/example.tsx", 'const message = "Open a Hangar GitHub issue";'), []);
});

test("allows a narrowly documented compatibility reference", () => {
  const allowlist = [
    {
      pathPattern: "^apps/web/legacy\\.tsx$",
      rules: ["plane-domain", "plane-email"],
      rationale: "Test fixture",
    },
  ];

  assert.deepEqual(findViolationsInText("apps/web/legacy.tsx", 'const bot = "intake@plane.so";', allowlist), []);
});

test("rejects the product name transliterated into another script or spelling", () => {
  for (const copy of [
    "Підключіть вашу організацію GitHub до Плейн.",
    "Подключите Плэйн к GitHub.",
    "깃허브 조직을 플레인과 연결하세요.",
    "プレーンに接続します。",
    "プレインに接続します。",
    "Συνδέστε το Πλέιν.",
    "连接到普兰。",
    "平面專業版",
    "平面专业版",
    "Plejn Pro",
    "Bir Pleyn workspeysi bağlayın",
  ]) {
    assert.deepEqual(
      findViolationsInText("packages/i18n/src/locales/xx/example.json", `"key": "${copy}"`).map(({ rule }) => rule),
      ["product-name-transliteration"],
      copy
    );
  }
});

test("accepts Hangar and ordinary words that resemble the transliterations", () => {
  for (const copy of [
    "Підключіть вашу організацію GitHub до Hangar.",
    "깃허브 조직을 Hangar와 연결하세요.",
    "플레인 텍스트로 붙여넣기",
    "プレーンテキストとして貼り付け",
    "平面设计",
    "Plein écran",
    "Planuj cykle",
    "plane geometry",
    "Плен",
  ]) {
    assert.deepEqual(findViolationsInText("packages/i18n/src/locales/xx/example.json", `"key": "${copy}"`), [], copy);
  }
});

test("rejects a translated rendering of the Hangar AI brand", () => {
  for (const copy of [
    "AI Czat",
    "AI Чат",
    "ШІ Чат",
    "Чат ИИ",
    "AIチャット",
    "AI 聊天",
    "인공지능 챗",
    "AI 채팅",
    "Chat AI",
    "Chat IA",
    "AI Čet",
    "AI Çet",
    "Obrolan AI",
  ]) {
    assert.deepEqual(
      findViolationsInText("packages/i18n/src/locales/xx/navigation.json", `"pi_chat": "${copy}"`).map(
        ({ rule }) => rule
      ),
      ["ai-brand-translation"],
      copy
    );
  }
});

test("accepts the Hangar AI brand followed by a translated noun", () => {
  for (const copy of [
    "Hangar AI",
    "Hangar AIチャットを試す",
    "试用Hangar AI聊天",
    "Hangar AI 채팅 시도",
    "AI-powered",
  ]) {
    assert.deepEqual(findViolationsInText("packages/i18n/src/locales/xx/tour.json", `"title": "${copy}"`), [], copy);
  }
});
