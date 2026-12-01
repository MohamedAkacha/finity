// French is the source language: the French text itself is the translation key.
// Arabic strings live in i18n.ar.ts. Switching language reloads the page, so module-level
// constants that call t() are translated too.
import { AR, AR_PATTERNS } from "./i18n.ar";

export type Lang = "fr" | "ar";
const STORAGE_KEY = "finity.lang";

function readLang(): Lang {
  try {
    return typeof localStorage !== "undefined" && localStorage.getItem(STORAGE_KEY) === "ar" ? "ar" : "fr";
  } catch {
    return "fr";
  }
}

let current: Lang = readLang();

export function getLang(): Lang {
  return current;
}

export function setLang(lang: Lang): void {
  try {
    localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* private mode: language is kept for this page only */
  }
  current = lang;
  location.reload();
}

/** Set <html lang dir> once at start-up. */
export function applyLang(): void {
  document.documentElement.lang = current;
  document.documentElement.dir = current === "ar" ? "rtl" : "ltr";
}

export function translate(lang: Lang, fr: string, vars?: Record<string, string | number>): string {
  const text = lang === "ar" ? AR[fr] ?? fr : fr;
  return vars ? text.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? "")) : text;
}

export function t(fr: string, vars?: Record<string, string | number>): string {
  return translate(current, fr, vars);
}

/** Locale for dates and numbers */
export function locale(): string {
  return current === "ar" ? "ar-TN" : "fr-TN";
}

/**
 * Translate a message produced by the server (validation issues, errors, match reasons).
 * Server texts stay in French (they are stored in the audit trail); in Arabic mode we
 * look them up exactly first, then through the patterns that carry numbers or names.
 */
export function translateMessage(lang: Lang, msg: string): string {
  if (lang !== "ar" || !msg) return msg;
  if (AR[msg]) return AR[msg];
  for (const [re, ar] of AR_PATTERNS) {
    const m = msg.match(re);
    if (m) return ar.replace(/\$(\d)/g, (_, i: string) => translateMessage(lang, m[Number(i)] ?? ""));
  }
  return msg;
}

export function tm(msg: string): string {
  return translateMessage(current, msg);
}
