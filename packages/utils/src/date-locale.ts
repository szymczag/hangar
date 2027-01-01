/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { format } from "date-fns";
import { observable, runInAction } from "mobx";

/**
 * The BCP 47 tag `Intl` should format with, for an app language code.
 *
 * The app stores Ukrainian as "ua", which `Intl` does not know: it would fall
 * back to the runtime default. Every other app code is already a valid tag.
 */
export function toIntlLocale(language: string): string;
export function toIntlLocale(language: string | undefined): string | undefined;
export function toIntlLocale(language: string | undefined) {
  return language === "ua" ? "uk" : language;
}

/**
 * The language dates are shown in. `@plane/i18n` sets it whenever the app language
 * changes, so dates always match the texts around them. It is observable because many
 * components show a date and no translated text: as observers they still re-render.
 */
const dateLocale = observable.box("en");

/** Follow the app language. Called by `@plane/i18n` only. */
export const setDateLocale = (language: string) => runInAction(() => dateLocale.set(toIntlLocale(language)));

/** The current date language, as a locale for `Intl`. */
export const getDateLocale = (): string => dateLocale.get();

const DAY_MONTH_YEAR: Intl.DateTimeFormatOptions = { day: "numeric", month: "short", year: "numeric" };
const MONTH_YEAR: Intl.DateTimeFormatOptions = { month: "short", year: "numeric" };
const LONG_MONTH_YEAR: Intl.DateTimeFormatOptions = { month: "long", year: "numeric" };

/**
 * What a date-fns token that spells out a month, a weekday or AM/PM asks for. `Intl` decides
 * the order and the punctuation, which differ by language. Tokens not listed here, such as
 * "yyyy-MM-dd", mean the same in every language and are never localized.
 */
const INTL_OPTIONS: Record<string, Intl.DateTimeFormatOptions> = {
  "MMM dd, yyyy": DAY_MONTH_YEAR,
  "MMM dd": { day: "numeric", month: "short" },
  MMM: { month: "short" },
  MMMM: { month: "long" },
  "MMM yyyy": MONTH_YEAR,
  "MMM, yyyy": MONTH_YEAR,
  "MMMM yyyy": LONG_MONTH_YEAR,
  "d MMMM, yyyy": { ...LONG_MONTH_YEAR, day: "numeric" },
  "MMM d, yyyy h:mma": { ...DAY_MONTH_YEAR, hour: "numeric", minute: "2-digit" },
  "hh:mm a": { hour: "2-digit", minute: "2-digit", hour12: true },
  EEE: { weekday: "short" },
  EEEE: { weekday: "long" },
  "EEEE, MMM d": { weekday: "long", day: "numeric", month: "short" },
  // The tokens react-day-picker and propel's Calendar use
  LLLL: { month: "long" },
  "LLLL y": LONG_MONTH_YEAR,
  "y LLLL": LONG_MONTH_YEAR,
  cccc: { weekday: "long" },
  cccccc: { weekday: "short" },
  PPPP: { ...LONG_MONTH_YEAR, day: "numeric", weekday: "long" },
};

// Building an `Intl` formatter is expensive, so each is kept for the next call.
const formatters = new Map<string, Intl.DateTimeFormat>();
const relativeFormatters = new Map<string, Intl.RelativeTimeFormat>();

/** A reused `Intl` formatter in the current language. `englishLocale` picks the English variant. */
export const getDateFormatter = (options: Intl.DateTimeFormatOptions, englishLocale: string = "en-US") => {
  const language = getDateLocale();
  const locale = language === "en" ? englishLocale : language;
  const key = `${locale}|${JSON.stringify(options)}`;
  let formatter = formatters.get(key);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(locale, options);
    formatters.set(key, formatter);
  }
  return formatter;
};

/** {@link getDateFormatter} for relative times: "3 dni temu". */
export const getRelativeTimeFormatter = (options: Intl.RelativeTimeFormatOptions = {}) => {
  const key = `${getDateLocale()}|${JSON.stringify(options)}`;
  let formatter = relativeFormatters.get(key);
  if (!formatter) {
    formatter = new Intl.RelativeTimeFormat(getDateLocale(), options);
    relativeFormatters.set(key, formatter);
  }
  return formatter;
};

/**
 * The date in the current language, or undefined where the English format applies: in
 * English, and for tokens that mean the same in every language.
 */
export const localizeDate = (date: Date, token: string): string | undefined => {
  const options = getDateLocale() === "en" ? undefined : INTL_OPTIONS[token];
  return options && getDateFormatter(options).format(date);
};

/** {@link localizeDate} for a range: "1–5 sty 2027". The parts both dates share are shown once. */
export const localizeDateRange = (from: Date, to: Date, token: string): string | undefined => {
  const options = getDateLocale() === "en" ? undefined : INTL_OPTIONS[token];
  return options && getDateFormatter(options).formatRange(from, to);
};

/** Drop-in for date-fns `format` where the result is shown to people. Never use it for data. */
export const formatLocalizedDate = (date: Date, token: string): string =>
  localizeDate(date, token) ?? format(date, token);

/** The name of a weekday, 0 being Sunday. */
export const formatWeekday = (day: number, token: "EEE" | "EEEE"): string =>
  // 1 January 2023 was a Sunday
  formatLocalizedDate(new Date(2023, 0, 1 + day), token);

// Kept per language: react-day-picker rebuilds its date library when these props change.
const calendarProps = new Map<string, { locale: { code: string }; dateLib: { format: typeof formatLocalizedDate } }>();

/**
 * Props that make propel's `Calendar` show month and day names in the current language. The code
 * also puts the year first where that is the custom. Nothing is passed in English.
 */
export const getCalendarLocaleProps = () => {
  const code = getDateLocale();
  if (code === "en") return undefined;
  let props = calendarProps.get(code);
  if (!props) {
    props = { locale: { code }, dateLib: { format: formatLocalizedDate } };
    calendarProps.set(code, props);
  }
  return props;
};
