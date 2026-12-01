import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, download } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Avatar, Card, EmptyState, PageHeader, Spinner } from "../components/ui";
import { useToast } from "../components/toast";
import { errorMessage, useApi } from "../hooks";
import { formatDate } from "../format";
import { ClientRow } from "./Clients";
import { t } from "../i18n";

interface ExportRow {
  id: string;
  client_name: string;
  date_from: string;
  date_to: string;
  fmt: string;
  entries_count: number;
  created_at: string;
}

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function presets() {
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth();
  const q = Math.floor(m / 3);
  return [
    { label: t("Ce mois"), from: iso(new Date(y, m, 1)), to: iso(new Date(y, m + 1, 0)) },
    { label: t("Mois dernier"), from: iso(new Date(y, m - 1, 1)), to: iso(new Date(y, m, 0)) },
    { label: t("Ce trimestre"), from: iso(new Date(y, q * 3, 1)), to: iso(new Date(y, q * 3 + 3, 0)) },
    { label: t("Cette année"), from: iso(new Date(y, 0, 1)), to: iso(new Date(y, 11, 31)) },
  ];
}

export default function Exports() {
  const clients = useApi<ClientRow[]>("/clients");
  const list = useApi<ExportRow[]>("/exports");
  const p = presets();
  const [form, setForm] = useState({ client_id: "", date_from: p[1].from, date_to: p[1].to, fmt: "xlsx", include_already_exported: false });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<ExportRow>("/exports", form);
      toast.success(t("{n} écriture(s) exportée(s)", { n: r.entries_count }));
      void list.reload();
      await download(`/exports/${r.id}/download`, `finity_${r.client_name}_${r.date_from}_${r.date_to}.${r.fmt}`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title={t("Exports")}
        subtitle={t("Générez le fichier d'écritures à importer dans votre logiciel comptable.")}
        actions={
          <Link to="/settings" className="btn ghost">
            <Icon name="settings" size={16} /> {t("Format des colonnes")}
          </Link>
        }
      />

      <Card title={t("Nouvel export")} icon="exports">
        <form className="stack" onSubmit={submit}>
          <div className="form-grid">
            <label className="field-label">
              {t("Client")}
              <select required value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })}>
                <option value="">{t("— Choisir un client —")}</option>
                {clients.data?.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              {t("Du")}
              <input type="date" value={form.date_from} onChange={(e) => setForm({ ...form, date_from: e.target.value })} />
            </label>
            <label className="field-label">
              {t("Au")}
              <input type="date" value={form.date_to} onChange={(e) => setForm({ ...form, date_to: e.target.value })} />
            </label>
            <label className="field-label">
              {t("Format")}
              <select value={form.fmt} onChange={(e) => setForm({ ...form, fmt: e.target.value })}>
                <option value="xlsx">{t("Excel (.xlsx)")}</option>
                <option value="csv">{t("CSV (séparateur ;)")}</option>
              </select>
            </label>
          </div>
          <div className="row">
            {p.map((x) => (
              <button
                key={x.label}
                type="button"
                className={`btn sm ${form.date_from === x.from && form.date_to === x.to ? "primary" : ""}`}
                onClick={() => setForm({ ...form, date_from: x.from, date_to: x.to })}
              >
                {x.label}
              </button>
            ))}
            <div className="spacer" />
            <label className="check">
              <input
                type="checkbox"
                checked={form.include_already_exported}
                onChange={(e) => setForm({ ...form, include_already_exported: e.target.checked })}
              />
              {t("Inclure les pièces déjà exportées")}
            </label>
            <button className="btn primary" disabled={busy}>
              {busy ? <Spinner /> : <Icon name="exports" size={16} />} {t("Exporter")}
            </button>
          </div>
          {error && <Alert kind="error">{error}</Alert>}
          <p className="muted small" style={{ margin: 0 }}>
            {t("Seules les pièces approuvées sont exportées. Après l'export, elles passent au statut « Exporté ».")}
          </p>
        </form>
      </Card>

      <Card title={t("Historique des exports")} icon="clock" padded={false} className="mt">
        {list.data && list.data.length === 0 ? (
          <EmptyState icon="exports" title={t("Aucun export")} text={t("Vos fichiers exportés apparaîtront ici, téléchargeables à tout moment.")} />
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t("Client")}</th>
                <th>{t("Période")}</th>
                <th>{t("Format")}</th>
                <th className="num">{t("Écritures")}</th>
                <th>{t("Créé le")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data?.map((x) => (
                <tr key={x.id}>
                  <td>
                    <div className="cell-main">
                      <Avatar name={x.client_name} size={28} />
                      <span className="title">{x.client_name}</span>
                    </div>
                  </td>
                  <td>
                    {formatDate(x.date_from)} → {formatDate(x.date_to)}
                  </td>
                  <td>
                    <span className="tag">{x.fmt.toUpperCase()}</span>
                  </td>
                  <td className="num">{x.entries_count}</td>
                  <td className="muted">{formatDate(x.created_at)}</td>
                  <td className="num">
                    <button
                      className="btn sm"
                      onClick={() => void download(`/exports/${x.id}/download`, `finity_${x.client_name}_${x.date_from}_${x.date_to}.${x.fmt}`)}
                    >
                      <Icon name="exports" size={14} /> {t("Télécharger")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
