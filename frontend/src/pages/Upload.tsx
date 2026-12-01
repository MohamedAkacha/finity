import { DragEvent, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { Icon, fileIcon } from "../components/Icon";
import { Alert, Card, PageHeader, Spinner } from "../components/ui";
import { useToast } from "../components/toast";
import { errorMessage, useApi } from "../hooks";
import { refreshCounters } from "../events";
import { ClientRow } from "./Clients";
import { t, tm } from "../i18n";
import { AI_MODE_LABELS } from "../workflow";

interface UploadResult {
  accepted: { id: string; filename: string; pages: number; credits_reserved: number }[];
  rejected: { filename: string; reason: string }[];
  balance: number | null;
}

const ACCEPT = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xml,.csv,.xlsx,.zip";
const ACCEPTED_TYPES = ["PDF", "JPG / PNG", t("XML El Fatoora"), "CSV / Excel", "ZIP"];

function sizeLabel(bytes: number) {
  return bytes > 1024 * 1024 ? t("{n} Mo", { n: (bytes / 1024 / 1024).toFixed(1) }) : t("{n} Ko", { n: Math.max(1, Math.round(bytes / 1024)) });
}

export default function Upload() {
  const [params] = useSearchParams();
  const clients = useApi<ClientRow[]>("/clients");
  const [clientId, setClientId] = useState(params.get("client_id") ?? "");
  const [period, setPeriod] = useState(new Date().toISOString().slice(0, 7));
  const [files, setFiles] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const toast = useToast();

  function add(list: FileList | null) {
    if (!list) return;
    setResult(null);
    setFiles((f) => [...f, ...Array.from(list)]);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    add(e.dataTransfer.files);
  }

  async function send() {
    if (!clientId || files.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const batch = await api.post<{ id: string }>("/batches", { client_id: clientId, period });
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      const r = await api.post<UploadResult>(`/batches/${batch.id}/files`, fd);
      setResult(r);
      setFiles([]);
      // the top bar shows the balance: reload it now (reservation) and after processing (real cost)
      refreshCounters([0, 4000, 12000, 30000]);
      if (r.accepted.length) toast.success(t("{n} document(s) envoyé(s) en traitement", { n: r.accepted.length }));
      if (r.rejected.length) toast.error(t("{n} fichier(s) refusé(s)", { n: r.rejected.length }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const totalBytes = files.reduce((s, f) => s + f.size, 0);
  const client = clients.data?.find((c) => c.id === clientId);
  const step = !clientId ? 1 : files.length === 0 ? 2 : 3;

  return (
    <>
      <PageHeader
        title={t("Importer des pièces")}
        subtitle={t("Factures, avoirs, certificats de retenue à la source et relevés bancaires.")}
      />

      <div className="step-list">
        {[t("Choisir le client"), t("Ajouter les fichiers"), t("Lancer le traitement")].map((label, i) => (
          <div key={label} className="row" style={{ gap: 10 }}>
            {i > 0 && <span className="step-sep" />}
            <span className={`step ${step > i + 1 ? "done" : step === i + 1 ? "active" : ""}`}>
              <span className="n">{step > i + 1 ? <Icon name="check" size={13} /> : i + 1}</span>
              {label}
            </span>
          </div>
        ))}
      </div>

      <Card>
        <div className="form-grid">
          <label className="field-label">
            {t("Client")}
            <select value={clientId} onChange={(e) => setClientId(e.target.value)}>
              <option value="">{t("— Choisir un client —")}</option>
              {clients.data?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            {t("Période comptable")}
            <input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} />
          </label>
        </div>
        {client && !client.tax_id && (
          <div style={{ marginTop: 14 }}>
            <Alert kind="warning">
              {t("Ce client n'a pas de matricule fiscal : les factures seront considérées comme des achats.")}{" "}
              <Link to={`/clients/${client.id}`}>{t("Compléter la fiche")}</Link>
            </Alert>
          </div>
        )}
        {client?.ai_mode && client.ai_mode !== "auto" && (
          <div style={{ marginTop: 14 }}>
            <Alert kind="warning">
              {t("Ce client est en mode « {mode} » : la lecture consomme plus de crédits.", { mode: AI_MODE_LABELS[client.ai_mode] })}{" "}
              <Link to={`/clients/${client.id}`}>{t("Modifier")}</Link>
            </Alert>
          </div>
        )}
        {clients.data && clients.data.length === 0 && (
          <div style={{ marginTop: 14 }}>
            <Alert kind="info">
              {t("Aucun client pour l'instant.")} <Link to="/clients">{t("Créez d'abord un client")}</Link>.
            </Alert>
          </div>
        )}
      </Card>

      <div
        className={`dropzone ${over ? "over" : ""}`}
        style={{ marginTop: 16 }}
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <div className="big-icon">
          <Icon name="upload" size={28} />
        </div>
        <h3>{t("Glissez vos fichiers ici")}</h3>
        <p className="muted" style={{ margin: 0 }}>
          {t("ou")} <span style={{ color: "var(--primary)", fontWeight: 600 }}>{t("parcourez votre ordinateur")}</span> {t("· 25 Mo max par fichier")}
        </p>
        <div className="chips">
          {ACCEPTED_TYPES.map((ty) => (
            <span key={ty} className="tag">
              {ty}
            </span>
          ))}
        </div>
        <input ref={input} type="file" multiple accept={ACCEPT} hidden onChange={(e) => add(e.target.files)} />
      </div>

      {files.length > 0 && (
        <Card
          title={t("{n} fichier(s) prêt(s) · {size}", { n: files.length, size: sizeLabel(totalBytes) })}
          icon="documents"
          padded={false}
          className="mt"
          actions={
            <div className="row">
              <button className="btn ghost sm" onClick={() => setFiles([])}>
                {t("Tout retirer")}
              </button>
              <button className="btn primary" disabled={!clientId || busy} onClick={send}>
                {busy ? <Spinner /> : <Icon name="zap" size={16} />}
                {busy ? t("Envoi en cours…") : t("Lancer le traitement")}
              </button>
            </div>
          }
        >
          {!clientId && (
            <div style={{ padding: "0 18px" }}>
              <Alert kind="warning">{t("Choisissez d'abord le client.")}</Alert>
            </div>
          )}
          <table>
            <tbody>
              {files.map((f, i) => (
                <tr key={`${f.name}-${i}`}>
                  <td>
                    <div className="cell-main">
                      <div className="file-icon">
                        <Icon name={fileIcon(f.name)} size={16} />
                      </div>
                      <span className="title">{f.name}</span>
                    </div>
                  </td>
                  <td className="num muted">{sizeLabel(f.size)}</td>
                  <td className="num" style={{ width: 50 }}>
                    <button className="icon-btn danger" onClick={() => setFiles(files.filter((_, k) => k !== i))} aria-label={t("Retirer")}>
                      <Icon name="x" size={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {error && (
        <div style={{ marginTop: 16 }}>
          <Alert kind="error">{error}</Alert>
        </div>
      )}

      {result && (
        <Card title={t("Résultat de l'envoi")} icon="check" className="mt">
          {result.accepted.length > 0 && (
            <Alert kind="success">
              {t("{n} document(s) en cours de traitement · {c} crédit(s) réservé(s), ajustés au coût réel après traitement.", {
                n: result.accepted.length,
                c: result.accepted.reduce((s, a) => s + a.credits_reserved, 0),
              })}
            </Alert>
          )}
          {result.rejected.map((r, i) => (
            <Alert key={i} kind="error">
              <strong>{r.filename}</strong> : {tm(r.reason)}
            </Alert>
          ))}
          <div className="row">
            <Link to={`/documents?client_id=${clientId}`} className="btn primary">
              <Icon name="eye" size={16} /> {t("Suivre le traitement")}
            </Link>
            <button className="btn ghost" onClick={() => setResult(null)}>
              {t("Importer d'autres pièces")}
            </button>
          </div>
        </Card>
      )}
    </>
  );
}
