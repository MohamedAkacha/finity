import { describe, expect, it } from "vitest";
import { autoTaskTitle, modeWarning, csvAmount, groupTasks, guessImapHost, invoiceTotals, obligationTitle, mailtoLink, periodLabel, reminderMessage, shiftPeriod, toCsv, unseenCount, whatsappLink } from "./workflow";

describe("periods", () => {
  it("names months in French and Tunisian Arabic", () => {
    expect(periodLabel("2026-11", "fr")).toBe("novembre 2026");
    expect(periodLabel("2026-01", "ar")).toBe("جانفي 2026");
    expect(periodLabel("bad", "fr")).toBe("bad");
  });
  it("moves across years", () => {
    expect(shiftPeriod("2026-01", -1)).toBe("2025-12");
    expect(shiftPeriod("2026-12", 1)).toBe("2027-01");
  });
});

describe("reminder to the client", () => {
  it("lists the missing documents in the chosen language", () => {
    const fr = reminderMessage("fr", "Cabinet Test", "Client SA", "2026-11", ["Relevé bancaire", "Factures de vente"]);
    expect(fr).toContain("novembre 2026");
    expect(fr).toContain("• Relevé bancaire\n• Factures de vente");
    expect(fr.endsWith("Cabinet Test")).toBe(true);
    expect(reminderMessage("ar", "Cabinet Test", "Client SA", "2026-11", ["كشف بنكي"])).toContain("نوفمبر 2026");
  });
  it("builds WhatsApp and e-mail links", () => {
    expect(whatsappLink("20 123 456", "Bonjour")).toBe("https://wa.me/21620123456?text=Bonjour");
    expect(whatsappLink("+216 20 123 456", "a b")).toBe("https://wa.me/21620123456?text=a%20b");
    expect(whatsappLink("0021620123456", "x")).toBe("https://wa.me/21620123456?text=x");
    expect(mailtoLink("a@b.tn", "Pièces", "x y")).toBe("mailto:a@b.tn?subject=Pi%C3%A8ces&body=x%20y");
  });
});

describe("csv", () => {
  it("quotes separators and starts with a BOM", () => {
    expect(toCsv([["Compte", "Libellé"], ["401", 'Achat; "SARL"']])).toBe('﻿Compte;Libellé\r\n401;"Achat; ""SARL"""');
  });
  it("formats amounts with a decimal comma and leaves zeros empty", () => {
    expect(csvAmount("1191.5")).toBe("1191,500");
    expect(csvAmount(0)).toBe("");
    expect(csvAmount(null)).toBe("");
  });
});

describe("notifications", () => {
  it("counts what arrived after the last visit", () => {
    const items = [{ at: "2026-11-18T10:00:00Z" }, { at: "2026-11-18T12:00:00Z" }];
    expect(unseenCount(items, null)).toBe(2);
    expect(unseenCount(items, "2026-11-18T11:00:00Z")).toBe(1);
  });
});

describe("mailbox", () => {
  it("guesses the IMAP server from the address", () => {
    expect(guessImapHost("factures@gmail.com")).toBe("imap.gmail.com");
    expect(guessImapHost("cab@hotmail.fr")).toBe("outlook.office365.com");
    expect(guessImapHost("factures@cabinet.tn")).toBe("imap.cabinet.tn");
    expect(guessImapHost("pas-une-adresse")).toBe("");
  });
});

describe("tax calendar", () => {
  it("names each obligation with its period", () => {
    expect(obligationTitle("Déclaration mensuelle", "2026-10")).toBe("Déclaration mensuelle — octobre 2026");
    expect(obligationTitle("Acompte provisionnel n°2", "2026-AP2")).toBe("Acompte provisionnel n°2 — 2026");
    expect(obligationTitle("Déclaration annuelle de l'IS", "2025")).toBe("Déclaration annuelle de l'IS — 2025");
  });
});

describe("office management", () => {
  it("computes a fee invoice like the server", () => {
    expect(invoiceTotals(["250", "100,5"], "19", "1")).toEqual({ ht: 350.5, vat: 66.595, stamp: 1, total: 418.095 });
    expect(invoiceTotals([], 19, 1).total).toBe(1);
  });
  it("titles automatic tasks in the interface language", () => {
    expect(autoTaskTitle({ kind: "deadline", title: "x", auto_key: "deadline:c1:monthly:2026-10" })).toBe("Déclaration mensuelle — octobre 2026");
    expect(autoTaskTitle({ kind: "review", title: "Réviser 3 pièce(s) — Alpha", auto_key: "review:c1:2026-W47" })).toBe("Réviser 3 pièce(s)");
    expect(autoTaskTitle({ kind: "missing", title: "x", auto_key: "missing:c1:2026-10" })).toContain("octobre 2026");
    expect(autoTaskTitle({ kind: "manual", title: "Bilan", auto_key: null })).toBe("Bilan");
  });
  it("groups tasks: late first, done last, empty groups dropped", () => {
    const g = groupTasks([{ bucket: "done" as const }, { bucket: "late" as const }, { bucket: "late" as const }]);
    expect(g.map((x) => [x.bucket, x.items.length])).toEqual([["late", 2], ["done", 1]]);
  });
});

describe("AI modes", () => {
  it("warns only when a mode uses more credits", () => {
    const m = { auto: 1, precise: 3, maximum: 6 };
    expect(modeWarning("auto", m)).toBeNull();
    expect(modeWarning("precise", m)).toContain("3");
    expect(modeWarning("maximum", m)).toContain("6");
  });
});
