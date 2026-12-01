// Pure helpers (unit-tested with vitest)
import { getLang, locale, t } from "./i18n";

export const STATUS_LABELS: Record<string, string> = {
  uploaded: t("En attente"),
  processing: t("En traitement"),
  to_review: t("À réviser"),
  approved: t("Approuvé"),
  exported: t("Exporté"),
  rejected: t("Rejeté"),
  failed: t("Échec"),
};

export const ROLE_LABELS: Record<string, string> = {
  admin: t("Administrateur"),
  accountant: t("Comptable"),
  staff: t("Employé"),
};

export const FIELD_LABELS: Record<string, string> = {
  number: t("N° facture"),
  date: t("Date"),
  seller_name: t("Vendeur"),
  seller_tax_id: t("MF vendeur"),
  buyer_name: t("Acheteur"),
  buyer_tax_id: t("MF acheteur"),
  currency: t("Devise"),
  total_ht: t("Total HT"),
  discount: t("Remise"),
  fodec: t("FODEC"),
  vat_breakdown: t("TVA par taux"),
  total_vat: t("Total TVA"),
  stamp_duty: t("Timbre"),
  total_ttc: t("Total TTC"),
  lines: t("Lignes"),
  original_invoice_number: t("Facture d'origine"),
  certificate_number: t("N° certificat"),
  payer_name: t("Payeur"),
  payer_tax_id: t("MF payeur"),
  beneficiary_name: t("Bénéficiaire"),
  beneficiary_tax_id: t("MF bénéficiaire"),
  gross_amount: t("Montant brut"),
  rate: t("Taux (%)"),
  withheld_amount: t("Montant retenu"),
  net_amount: t("Net servi"),
  related_invoices: t("Factures liées"),
  bank_name: t("Banque"),
  account_number: t("Compte / RIB"),
  period_start: t("Début période"),
  period_end: t("Fin période"),
  opening_balance: t("Solde initial"),
  closing_balance: t("Solde final"),
  provider_name: t("Fournisseur"),
  provider_tax_id: t("MF fournisseur"),
  customer_reference: t("Réf. abonné"),
  other_taxes: t("Autres taxes"),
  due_date: t("Échéance"),
  merchant_name: t("Commerçant"),
  merchant_tax_id: t("MF commerçant"),
  category: t("Catégorie"),
  payment_method: t("Mode de paiement"),
};

export function statusLabel(s: string): string {
  return STATUS_LABELS[s] ?? s;
}

/** 1191.5 -> "1 191,500" (Tunisian dinar, 3 decimals) */
export function formatTND(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const n = typeof value === "number" ? value : Number(String(value).replace(",", "."));
  if (!Number.isFinite(n)) return String(value);
  const [int, dec] = Math.abs(n).toFixed(3).split(".");
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return isolateLtr(`${n < 0 ? "-" : ""}${grouped},${dec}`, getLang() === "ar");
}

/**
 * In Arabic (right-to-left) pages, "2 380,000" would be displayed as "380,000 2" because the
 * space between digit groups takes the direction of the page. Wrapping the number in a
 * left-to-right isolate keeps it readable. French pages are left unchanged.
 */
export function isolateLtr(text: string, rtl: boolean): string {
  return rtl && text ? `\u2066${text}\u2069` : text;
}

/** "1 191,500" | "1191.5" -> 1191.5 */
export function parseAmount(input: string): number | null {
  const s = input.replace(/\s| /g, "");
  if (!s) return null;
  let normalized = s;
  if (s.includes(",") && s.includes(".")) {
    normalized = s.lastIndexOf(",") > s.lastIndexOf(".") ? s.replace(/\./g, "").replace(",", ".") : s.replace(/,/g, "");
  } else if (s.includes(",")) {
    normalized = s.replace(",", ".");
  }
  const n = Number(normalized);
  return Number.isFinite(n) ? n : null;
}

export function confidenceLevel(c: number | null | undefined): "high" | "medium" | "low" {
  if (c === null || c === undefined) return "low";
  if (c >= 0.9) return "high";
  if (c >= 0.6) return "medium";
  return "low";
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(locale(), { day: "2-digit", month: "2-digit", year: "numeric" });
}

export interface EntryLine {
  account: string;
  label: string;
  debit: string;
  credit: string;
}

/** Totals in millimes to avoid floating-point drift */
export function entryTotals(lines: EntryLine[]): { debit: number; credit: number; balanced: boolean } {
  const toMillimes = (v: string) => Math.round((parseAmount(v || "0") ?? 0) * 1000);
  const debit = lines.reduce((s, l) => s + toMillimes(l.debit), 0);
  const credit = lines.reduce((s, l) => s + toMillimes(l.credit), 0);
  return { debit: debit / 1000, credit: credit / 1000, balanced: Math.abs(debit - credit) <= 10 };
}

/** Scale a bbox from page-image pixels to the displayed image size */
export function scaleBox(
  bbox: [number, number, number, number],
  natural: { width: number; height: number },
  displayed: { width: number; height: number },
): { left: number; top: number; width: number; height: number } {
  const sx = displayed.width / natural.width;
  const sy = displayed.height / natural.height;
  const [x0, y0, x1, y1] = bbox;
  return { left: x0 * sx, top: y0 * sy, width: (x1 - x0) * sx, height: (y1 - y0) * sy };
}

/** Order extracted fields like the document schema (the database does not keep key order).
 *  Unknown names keep their place after the known ones. */
export function orderFields(names: string[], order: string[]): string[] {
  const rank = new Map(order.map((n, i) => [n, i]));
  return [...names].sort((a, b) => (rank.get(a) ?? 1e6) - (rank.get(b) ?? 1e6));
}

/** Scroll position that puts an element in the middle of its scrolling container (review viewer). */
export function centeredScrollTop(scrollTop: number, containerTop: number, containerHeight: number, elTop: number, elHeight: number): number {
  return Math.max(0, Math.round(scrollTop + (elTop - containerTop) - (containerHeight - elHeight) / 2));
}
