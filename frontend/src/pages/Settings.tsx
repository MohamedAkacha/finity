import { useEffect, useState } from "react";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Card, PageHeader } from "../components/ui";
import { useToast } from "../components/toast";
import { errorMessage, useApi } from "../hooks";
import { t } from "../i18n";
import { InboxSettings } from "../components/InboxSettings";
import { AI_MODE_HINTS, AI_MODE_LABELS, AI_MODES, AiMode, modeWarning } from "../workflow";

interface OfficeSettings {
  name: string;
  tax_id: string | null;
  accounting_software: string | null;
  accounts: Record<string, string>;
  default_accounts: Record<string, string>;
  fodec_as_cost: boolean;
  export: { columns: string[]; delimiter: string; decimal_comma: boolean; date_format: string };
  export_columns_available: Record<string, string>;
  holidays?: string[];
  ai_mode?: AiMode;
  mode_multipliers?: Record<string, number>;
}

const ACCOUNT_GROUPS: { title: string; keys: [string, string][] }[] = [
  {
    title: t("Achats"),
    keys: [
      ["purchase_expense", t("Achats / charges (par défaut)")],
      ["supplier", t("Fournisseurs")],
      ["vat_deductible", t("TVA déductible")],
      ["stamp_purchase", t("Timbre sur achats")],
      ["fodec_purchase", t("FODEC sur achats")],
    ],
  },
  {
    title: t("Ventes"),
    keys: [
      ["sale_revenue", t("Ventes")],
      ["customer", t("Clients")],
      ["vat_collected", t("TVA collectée")],
      ["stamp_sale", t("Timbre sur ventes")],
      ["fodec_sale", t("FODEC sur ventes")],
    ],
  },
  {
    title: t("Retenues & banque"),
    keys: [
      ["withholding_receivable", t("Retenues à la source subies")],
      ["withholding_payable", t("Retenues à la source à payer")],
      ["bank", t("Banque")],
      ["suspense", t("Compte d'attente (opérations bancaires)")],
      ["cash", t("Caisse")],
    ],
  },
  {
    title: t("Factures STEG, SONEDE, télécom & tickets"),
    keys: [
      ["utility_energy", t("Électricité et gaz (STEG)")],
      ["utility_water", t("Eau (SONEDE)")],
      ["utility_telecom", t("Téléphone et internet")],
      ["receipt_expense", t("Tickets et petites dépenses")],
    ],
  },
];

export default function Settings() {
  const { data, error } = useApi<OfficeSettings>("/settings/office");
  const [form, setForm] = useState<OfficeSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const toast = useToast();
  useEffect(() => setForm(data), [data]);
  if (error) return <Alert kind="error">{error}</Alert>;
  if (!form) return <p className="muted">{t("Chargement…")}</p>;

  async function save() {
    setSaving(true);
    try {
      const r = await api.patch<OfficeSettings>("/settings/office", {
        name: form!.name,
        tax_id: form!.tax_id,
        accounting_software: form!.accounting_software,
        accounts: form!.accounts,
        fodec_as_cost: form!.fodec_as_cost,
        export: form!.export,
        holidays: form!.holidays ?? [],
        ai_mode: form!.ai_mode ?? "auto",
      });
      setForm(r);
      toast.success(t("Paramètres enregistrés"));
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setSaving(false);
    }
  }

  const toggleColumn = (c: string) => {
    const cols = form.export.columns.includes(c) ? form.export.columns.filter((x) => x !== c) : [...form.export.columns, c];
    setForm({ ...form, export: { ...form.export, columns: cols } });
  };
  const moveColumn = (i: number, dir: -1 | 1) => {
    const cols = [...form.export.columns];
    const j = i + dir;
    if (j < 0 || j >= cols.length) return;
    [cols[i], cols[j]] = [cols[j], cols[i]];
    setForm({ ...form, export: { ...form.export, columns: cols } });
  };

  return (
    <>
      <PageHeader
        title={t("Paramètres du cabinet")}
        subtitle={t("Comptes utilisés pour les écritures proposées et format des exports.")}
        actions={
          <button className="btn primary" disabled={saving} onClick={save}>
            <Icon name="check" size={16} /> {t("Enregistrer")}
          </button>
        }
      />

      <div className="settings-layout">
        <nav className="settings-nav">
          <a href="#cabinet">
            <Icon name="clients" size={16} /> {t("Cabinet")}
          </a>
          <a href="#ia">
            <Icon name="sparkles" size={16} /> {t("Intelligence artificielle")}
          </a>
          <a href="#comptes">
            <Icon name="receipt" size={16} /> {t("Comptes")}
          </a>
          <a href="#export">
            <Icon name="exports" size={16} /> {t("Format d'export")}
          </a>
          <a href="#reception">
            <Icon name="mail" size={16} /> {t("Réception par e-mail")}
          </a>
        </nav>

        <div className="stack">
          <Card title={t("Cabinet")} icon="clients">
            <div id="cabinet" className="form-grid">
              <label className="field-label">
                {t("Nom du cabinet")}
                <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </label>
              <label className="field-label">
                {t("Matricule fiscal")}
                <input className="mono" value={form.tax_id ?? ""} onChange={(e) => setForm({ ...form, tax_id: e.target.value })} />
              </label>
              <label className="field-label">
                {t("Logiciel comptable utilisé")}
                <input
                  value={form.accounting_software ?? ""}
                  placeholder={t("ex. Sage, Ciel…")}
                  onChange={(e) => setForm({ ...form, accounting_software: e.target.value })}
                />
              </label>
              <label className="field-label">
                {t("Jours fériés en plus (Aïd…), pour le calendrier fiscal")}
                <input
                  className="mono"
                  placeholder="2026-03-20, 2026-05-27"
                  value={(form.holidays ?? []).join(", ")}
                  onChange={(e) => setForm({ ...form, holidays: e.target.value.split(/[,;\s]+/).filter(Boolean) })}
                />
              </label>
            </div>
          </Card>

          <Card title={t("Intelligence artificielle")} icon="sparkles">
            <div id="ia" className="stack">
              <p className="muted" style={{ margin: 0 }}>
                {t("Niveau de lecture par défaut pour tous les clients. Il peut être changé pour un client (fiche client) ou pour un document (bouton Retraiter).")}
              </p>
              {AI_MODES.map((m) => (
                <label key={m} className={`mode-option ${(form.ai_mode ?? "auto") === m ? "on" : ""}`}>
                  <input type="radio" name="ai_mode" checked={(form.ai_mode ?? "auto") === m} onChange={() => setForm({ ...form, ai_mode: m })} />
                  <span style={{ flex: 1 }}>
                    <strong>{AI_MODE_LABELS[m]}</strong>
                    <span className="muted small" style={{ display: "block" }}>
                      {AI_MODE_HINTS[m]}
                    </span>
                  </span>
                  <span className="tag">{t("{n} × crédits", { n: form.mode_multipliers?.[m] ?? 1 })}</span>
                </label>
              ))}
              {modeWarning(form.ai_mode ?? "auto", form.mode_multipliers ?? {}) && (
                <Alert kind="warning">{modeWarning(form.ai_mode ?? "auto", form.mode_multipliers ?? {})}</Alert>
              )}
            </div>
          </Card>

          <Card title={t("Comptes des écritures proposées")} icon="receipt">
            <div id="comptes">
              <Alert kind="warning">{t("Les comptes par défaut sont indicatifs. Vérifiez-les avec votre plan comptable avant la première utilisation.")}</Alert>
              {ACCOUNT_GROUPS.map((g) => (
                <div key={g.title} style={{ marginTop: 14 }}>
                  <h3 style={{ marginBottom: 10 }}>{g.title}</h3>
                  <div className="form-grid">
                    {g.keys.map(([k, label]) => (
                      <label key={k} className="field-label">
                        {label}
                        <input
                          className="mono"
                          value={form.accounts[k] ?? ""}
                          placeholder={form.default_accounts[k]}
                          onChange={(e) => setForm({ ...form, accounts: { ...form.accounts, [k]: e.target.value } })}
                        />
                      </label>
                    ))}
                  </div>
                </div>
              ))}
              <label className="check" style={{ marginTop: 16 }}>
                <input type="checkbox" checked={form.fodec_as_cost} onChange={(e) => setForm({ ...form, fodec_as_cost: e.target.checked })} />
                {t("FODEC sur achats incorporé au coût d'achat")}
              </label>
            </div>
          </Card>

          <Card title={t("Format d'export")} icon="exports">
            <div id="export" className="stack">
              <div>
                <div className="field-label" style={{ marginBottom: 8 }}>
                  {t("Colonnes disponibles")}
                </div>
                <div className="row">
                  {Object.entries(form.export_columns_available).map(([k, v]) => (
                    <label key={k} className="check">
                      <input type="checkbox" checked={form.export.columns.includes(k)} onChange={() => toggleColumn(k)} />
                      {t(v)}
                    </label>
                  ))}
                </div>
              </div>
              <div>
                <div className="field-label" style={{ marginBottom: 8 }}>
                  {t("Ordre des colonnes dans le fichier")}
                </div>
                <div className="row">
                  {form.export.columns.map((c, i) => (
                    <span key={c} className="tag indigo" style={{ padding: "4px 6px", gap: 2 }}>
                      <button className="icon-btn" style={{ padding: 2 }} onClick={() => moveColumn(i, -1)} aria-label={t("Avancer")}>
                        <Icon name="chevronLeft" size={12} />
                      </button>
                      {t(form.export_columns_available[c] ?? c)}
                      <button className="icon-btn" style={{ padding: 2 }} onClick={() => moveColumn(i, 1)} aria-label={t("Reculer")}>
                        <Icon name="chevronRight" size={12} />
                      </button>
                    </span>
                  ))}
                </div>
              </div>
              <div className="form-grid">
                <label className="field-label">
                  {t("Séparateur CSV")}
                  <select value={form.export.delimiter} onChange={(e) => setForm({ ...form, export: { ...form.export, delimiter: e.target.value } })}>
                    <option value=";">{t("Point-virgule (;)")}</option>
                    <option value=",">{t("Virgule (,)")}</option>
                    <option value={"\t"}>{t("Tabulation")}</option>
                  </select>
                </label>
                <label className="field-label">
                  {t("Format de date")}
                  <select value={form.export.date_format} onChange={(e) => setForm({ ...form, export: { ...form.export, date_format: e.target.value } })}>
                    <option value="%d/%m/%Y">{t("JJ/MM/AAAA")}</option>
                    <option value="%Y-%m-%d">{t("AAAA-MM-JJ")}</option>
                    <option value="%d%m%Y">{t("JJMMAAAA")}</option>
                  </select>
                </label>
              </div>
              <label className="check">
                <input
                  type="checkbox"
                  checked={form.export.decimal_comma}
                  onChange={(e) => setForm({ ...form, export: { ...form.export, decimal_comma: e.target.checked } })}
                />
                {t("Virgule décimale (1 191,500 au lieu de 1191.500)")}
              </label>
            </div>
          </Card>

          <InboxSettings />
        </div>
      </div>
    </>
  );
}
