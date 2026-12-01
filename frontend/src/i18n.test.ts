import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { translate, translateMessage } from "./i18n";
import { AR, AR_PATTERNS } from "./i18n.ar";

const SRC = fileURLToPath(new URL(".", import.meta.url));
const BACKEND = join(SRC, "..", "..", "backend", "app");

function files(dir: string, ext: RegExp): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) return files(p, ext);
    return ext.test(name) ? [p] : [];
  });
}

/** Every French text passed to t("…") in the interface. */
function interfaceKeys(): Set<string> {
  const keys = new Set<string>();
  for (const f of files(SRC, /\.tsx?$/)) {
    if (/\.test\.ts$|i18n(\.ar)?\.ts$/.test(f)) continue;
    const src = readFileSync(f, "utf8");
    for (const m of src.matchAll(/\bt\("((?:[^"\\]|\\.)*)"/g)) keys.add(JSON.parse(`"${m[1]}"`));
  }
  return keys;
}

describe("Arabic translation is complete", () => {
  it("has an Arabic text for every t(\"…\") of the interface", () => {
    const keys = interfaceKeys();
    expect(keys.size > 300).toBe(true);
    const missing = [...keys].filter((k) => !AR[k]);
    expect(missing).toEqual([]);
  });

  it("keeps the same {placeholders} in Arabic as in French", () => {
    const broken = Object.entries(AR).filter(([fr, ar]) => {
      const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(",");
      return vars(fr) !== vars(ar);
    });
    expect(broken).toEqual([]);
  });

  it("translates the field labels used in server messages", () => {
    const common = readFileSync(join(BACKEND, "engine", "common.py"), "utf8");
    const block = common.slice(common.indexOf("FIELD_LABELS"), common.indexOf("}", common.indexOf("FIELD_LABELS")));
    const labels = [...block.matchAll(/"[a-z_]+": "([^"]+)"/g)].map((m) => m[1]);
    expect(labels.length > 10).toBe(true);
    expect(labels.filter((l) => !AR[l])).toEqual([]);
  });

  it("translates the export column titles shown in the settings", () => {
    const exp = readFileSync(join(BACKEND, "engine", "export.py"), "utf8");
    const block = exp.slice(exp.indexOf("COLUMN_TITLES"), exp.indexOf("}", exp.indexOf("COLUMN_TITLES")));
    const titles = [...block.matchAll(/"[a-z_]+": "([^"]+)"/g)].map((m) => m[1]);
    expect(titles.length > 5).toBe(true);
    expect(titles.filter((l) => !AR[l])).toEqual([]);
  });

  it("translates the monthly checklist of documents", () => {
    const src = readFileSync(join(BACKEND, "engine", "workflow.py"), "utf8");
    const block = src.slice(src.indexOf("CHECKLIST = {"), src.indexOf("}", src.indexOf("CHECKLIST = {")));
    const labels = [...block.matchAll(/"[a-z_]+": "([^"]+)"/g)].map((m) => m[1]);
    expect(labels.length).toBe(6);
    expect(labels.filter((l) => !AR[l])).toEqual([]);
  });

  it("translates every fixed message the server can show", () => {
    const messages = new Set<string>();
    for (const f of files(BACKEND, /\.py$/)) {
      const src = readFileSync(f, "utf8");
      const patterns = [
        /HTTPException\(\s*\d+,\s*"([^"]+)"/g, // API errors
        /Issue\(\s*"[a-z_]+",\s*"(?:error|warning)",\s*"([^"]+)"/g, // validation issues
        /reasons\.append\("([^"]+)"\)/g, // reconciliation reasons
        /note="([^"]+)"/g, // credit ledger notes
        /^ {4}label = "([^"]+)"/gm, // document type labels
      ];
      for (const re of patterns) for (const m of src.matchAll(re)) messages.add(m[1]);
    }
    expect(messages.size > 30).toBe(true);
    const untranslated = [...messages].filter((m) => translateMessage("ar", m) === m && !AR[m]);
    expect(untranslated).toEqual([]);
  });
});

describe("translate", () => {
  it("returns French unchanged and fills placeholders", () => {
    expect(translate("fr", "Documents")).toBe("Documents");
    expect(translate("fr", "{n} crédits", { n: 12 })).toBe("12 crédits");
  });

  it("uses Arabic when available and falls back to French otherwise", () => {
    expect(translate("ar", "Documents")).toBe("الوثائق");
    expect(translate("ar", "{n} crédits", { n: 12 })).toBe("12 وحدة");
    expect(translate("ar", "Texte sans traduction")).toBe("Texte sans traduction");
  });
});

describe("translateMessage (server texts)", () => {
  it("leaves French untouched in French mode", () => {
    expect(translateMessage("fr", "Date illisible")).toBe("Date illisible");
  });

  it("translates exact messages and messages with values", () => {
    expect(translateMessage("ar", "Date illisible")).toBe("تاريخ غير مقروء");
    expect(translateMessage("ar", "Champ obligatoire manquant : N° facture")).toBe("حقل إجباري ناقص: رقم الفاتورة");
    expect(translateMessage("ar", "Ligne 4 : aucun montant")).toBe("السطر 4: لا يوجد مبلغ");
    expect(translateMessage("ar", "Écriture déséquilibrée : débit 100.000 ≠ crédit 90.000")).toBe(
      "قيد غير متوازن: المدين 100.000 ≠ الدائن 90.000",
    );
    expect(translateMessage("ar", "N° FA-2026-0143 dans le libellé")).toBe("الرقم FA-2026-0143 موجود في التسمية");
    expect(translateMessage("ar", "3 jour(s) après le document")).toBe("3 يوم بعد الوثيقة");
  });

  it("covers the computed messages of the accounting checks", () => {
    const samples = [
      "HT 1000.000 + FODEC 10.000 + TVA 190.000 + timbre 1.000 = 1201.000, la facture indique 1191.000",
      "HT 80.000 + TVA 15.200 + taxes 2.000 + timbre 0.000 = 97.200, la facture indique 97.000",
      "TVA 19% : 1000.000 × 19% = 190.000, la facture indique 180.000",
      "Somme des TVA par taux (190.000) ≠ total TVA (180.000)",
      "Bases TVA (1000.000) ≠ total HT (900.000)",
      "1000.000 × 1.5% = 15.000, le certificat indique 14.000",
      "Brut − retenue = 985.000, net indiqué 980.000",
      "Solde initial 5000.000 + crédits 3000.000 − débits 569.100 = 7430.900, solde final indiqué 7400.000. Une ligne manque ou est mal lue.",
      "Taux de TVA inhabituel : 12%",
      "Taux de retenue inhabituel : 4%",
      "Catégorie inconnue : loisirs",
      "Nom « Steg » dans le libellé",
      "Même document déjà importé (facture.pdf) : même partenaire et même numéro",
      "Ligne 2 : date antérieure à la précédente",
    ];
    for (const s of samples) expect(translateMessage("ar", s) !== s).toBe(true);
  });

  it("has valid patterns", () => {
    for (const [re, ar] of AR_PATTERNS) {
      expect(re instanceof RegExp).toBe(true);
      expect(ar.length > 0).toBe(true);
    }
  });
});
