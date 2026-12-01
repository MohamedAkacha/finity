// Pure helpers for the productivity pages (unit-tested with vitest).
import { getLang, t } from "./i18n";
import type { Lang } from "./i18n";

const MONTHS: Record<Lang, string[]> = {
  fr: ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"],
  ar: ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان", "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"],
};

/** "2026-11" -> "novembre 2026" / "نوفمبر 2026" (Tunisian month names in Arabic). */
export function periodLabel(period: string, lang: Lang): string {
  const [y, m] = period.split("-").map(Number);
  if (!y || !m || m < 1 || m > 12) return period;
  return `${MONTHS[lang][m - 1]} ${y}`;
}

export function shiftPeriod(period: string, months: number): string {
  const [y, m] = period.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + months, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

/** Message sent to the client company to ask for the missing documents of the month. */
export function reminderMessage(lang: Lang, office: string, client: string, period: string, missing: string[]): string {
  const month = periodLabel(period, lang);
  const list = missing.map((m) => `• ${m}`).join("\n");
  if (lang === "ar") {
    return `السلام عليكم،\n\nلإتمام محاسبة ${client} لشهر ${month}، نحتاج الوثائق التالية:\n${list}\n\nيمكنكم إرسالها بالصور أو PDF. شكراً لتعاونكم.\n${office}`;
  }
  return `Bonjour,\n\nPour finaliser la comptabilité de ${client} du mois de ${month}, il nous manque :\n${list}\n\nVous pouvez nous les envoyer en photo ou en PDF. Merci d'avance.\n${office}`;
}

/** wa.me link: Tunisian numbers without country code get +216. */
export function whatsappLink(phone: string | null | undefined, text: string): string {
  let digits = (phone ?? "").replace(/\D/g, "");
  if (digits.startsWith("00")) digits = digits.slice(2);
  if (digits.length === 8) digits = `216${digits}`;
  return `https://wa.me/${digits}?text=${encodeURIComponent(text)}`;
}

export function mailtoLink(email: string | null | undefined, subject: string, body: string): string {
  return `mailto:${email ?? ""}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

/** CSV with ";" (Excel in French/Tunisian locale) and a BOM so accents open correctly. */
export function toCsv(rows: (string | number | null | undefined)[][]): string {
  const cell = (v: string | number | null | undefined) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[";\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return "﻿" + rows.map((r) => r.map(cell).join(";")).join("\r\n");
}

/** Amount for CSV: "1191.5" -> "1191,500" (Excel reads it as a number with a French locale). */
export function csvAmount(v: string | number | null | undefined): string {
  const n = Number(v);
  return v === null || v === undefined || v === "" || !Number.isFinite(n) || n === 0 ? "" : n.toFixed(3).replace(".", ",");
}

export function unseenCount(items: { at: string }[], lastSeen: string | null): number {
  if (!lastSeen) return items.length;
  return items.filter((i) => i.at > lastSeen).length;
}

/** Known IMAP servers: the office only types its address. */
export function guessImapHost(address: string): string {
  const domain = address.split("@")[1]?.toLowerCase() ?? "";
  if (domain === "gmail.com" || domain === "googlemail.com") return "imap.gmail.com";
  if (["outlook.com", "hotmail.com", "live.com", "hotmail.fr", "outlook.fr"].includes(domain)) return "outlook.office365.com";
  if (domain === "yahoo.com" || domain === "yahoo.fr") return "imap.mail.yahoo.com";
  return domain ? `imap.${domain}` : "";
}

/** Obligation name with its period: "Déclaration mensuelle — octobre 2026". */
export function obligationTitle(label: string, period: string): string {
  if (/^\d{4}-\d{2}$/.test(period)) return `${t(label)} — ${periodLabel(period, getLang())}`;
  if (/^\d{4}-AP\d$/.test(period))
    return t("{what} n°{n} — {year}", { what: t(label.replace(/ n°\d$/, "")), n: period.slice(-1), year: period.slice(0, 4) });
  return `${t(label)} — ${period}`;
}

/** Live preview of a fee invoice (the server computes the stored amounts the same way). */
export function invoiceTotals(amounts: (string | number)[], vatRate: string | number, stamp: string | number) {
  const r3 = (x: number) => Math.round(x * 1000) / 1000;
  const num = (x: string | number) => Number(String(x).replace(/\s/g, "").replace(",", ".")) || 0;
  const ht = r3(amounts.reduce<number>((s, a) => s + num(a), 0));
  const vat = r3((ht * num(vatRate)) / 100);
  const st = r3(num(stamp));
  return { ht, vat, stamp: st, total: r3(ht + vat + st) };
}

export type TaskBucket = "late" | "today" | "week" | "later" | "none" | "done";
export const TASK_BUCKETS: TaskBucket[] = ["late", "today", "week", "later", "none", "done"];

/** Groups tasks in the order of the list, keeping only non-empty groups. */
export function groupTasks<T extends { bucket: TaskBucket }>(items: T[]): { bucket: TaskBucket; items: T[] }[] {
  return TASK_BUCKETS.map((bucket) => ({ bucket, items: items.filter((i) => i.bucket === bucket) })).filter((g) => g.items.length > 0);
}

export const OBLIGATION_LABELS: Record<string, string> = {
  monthly: "Déclaration mensuelle",
  acompte: "Acompte provisionnel",
  is_annual: "Déclaration annuelle de l'IS",
  irpp_annual: "Déclaration annuelle de l'IRPP",
};

/** Title of a task created by FINITY, in the interface language (the stored title is French). */
export function autoTaskTitle(task: { kind: string; title: string; auto_key?: string | null }): string {
  const parts = (task.auto_key ?? "").split(":");
  if (task.kind === "deadline" && parts.length === 4) return obligationTitle(OBLIGATION_LABELS[parts[2]] ?? parts[2], parts[3]);
  if (task.kind === "review") return t("Réviser {n} pièce(s)", { n: task.title.match(/\d+/)?.[0] ?? "" });
  if (task.kind === "missing" && parts.length === 3)
    return t("Relancer le client pour les pièces manquantes de {period}", { period: periodLabel(parts[2], getLang()) });
  return task.title;
}

export type AiMode = "auto" | "precise" | "maximum";
export const AI_MODES: AiMode[] = ["auto", "precise", "maximum"];
export const AI_MODE_LABELS: Record<AiMode, string> = {
  auto: t("Automatique (recommandé)"),
  precise: t("Précis"),
  maximum: t("Maximum"),
};
export const AI_MODE_HINTS: Record<AiMode, string> = {
  auto: t("Modèle rapide d'abord, plus puissant seulement si les contrôles échouent"),
  precise: t("Modèle puissant pour chaque document (Claude Sonnet)"),
  maximum: t("Le modèle le plus puissant (Claude Opus), pour les documents très difficiles"),
};

/** Warning shown before choosing a mode that uses more credits than Automatique. */
export function modeWarning(mode: AiMode, multipliers: Record<string, number>): string | null {
  const m = multipliers[mode] ?? 1;
  const base = multipliers.auto ?? 1;
  return m > base ? t("Ce mode consomme {n} fois plus de crédits par page que le mode Automatique.", { n: m / base }) : null;
}
