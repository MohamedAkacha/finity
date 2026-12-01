import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Icon, fileIcon } from "../components/Icon";
import { Alert, Card, ConfidenceBadge, EmptyState, PageHeader, SkeletonRows, StatusBadge, Tabs } from "../components/ui";
import { formatDate } from "../format";
import { useApi } from "../hooks";
import { refreshCounters } from "../events";
import { ClientRow } from "./Clients";
import { t } from "../i18n";
import { SafeApproval } from "../components/SafeApproval";
import { User } from "../api";

export interface DocSummary {
  id: string;
  filename: string;
  client_id: string;
  client_name: string | null;
  doc_type: string | null;
  doc_type_label: string | null;
  status: string;
  confidence: number | null;
  pages: number;
  source: string | null;
  duplicate_of: string | null;
  error: string | null;
  credits_used: number;
  created_at: string;
}

interface Page {
  total: number;
  page: number;
  size: number;
  items: DocSummary[];
}

type StatusTab = "" | "to_review" | "processing" | "approved" | "exported" | "failed" | "rejected";
const TAB_STATUSES: Record<StatusTab, string> = {
  "": "",
  to_review: "to_review",
  processing: "uploaded,processing",
  approved: "approved",
  exported: "exported",
  failed: "failed",
  rejected: "rejected",
};

const SOURCE_LABELS: Record<string, string> = {
  teif: t("XML El Fatoora"),
  tabular: "CSV / Excel",
  digital_pdf: t("PDF numérique"),
  ocr: t("Scan (OCR)"),
};

export default function Documents({ user }: { user: User }) {
  const canApprove = user.role !== "staff";
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const clients = useApi<ClientRow[]>("/clients");
  const types = useApi<{ code: string; label: string }[]>("/documents/meta/types");
  const stats = useApi<{ by_status: Record<string, number> }>("/stats/overview");
  const query = params.toString();
  const { data, error, loading, reload } = useApi<Page>(`/documents?${query}`);
  const [q, setQ] = useState(params.get("q") ?? "");

  const currentTab = (Object.entries(TAB_STATUSES).find(([, v]) => v === (params.get("status") ?? ""))?.[0] ?? "") as StatusTab;

  // Auto-refresh while documents are being processed
  useEffect(() => {
    const pending = data?.items.some((d) => d.status === "uploaded" || d.status === "processing");
    if (!pending) return;
    const timer = setTimeout(() => {
      void reload();
      void stats.reload();
      refreshCounters();
    }, 3000);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, reload]);

  useEffect(() => setQ(params.get("q") ?? ""), [params]);

  function setFilter(key: string, value: string) {
    const p = new URLSearchParams(params);
    if (value) p.set(key, value);
    else p.delete(key);
    if (key !== "page") p.delete("page"); // a new filter starts again at page 1
    setParams(p);
  }

  const bs = stats.data?.by_status ?? {};
  const count = (k: StatusTab) =>
    k === "" ? Object.values(bs).reduce((a, b) => a + b, 0) : TAB_STATUSES[k].split(",").reduce((a, s) => a + (bs[s] ?? 0), 0);
  const page = Number(params.get("page") ?? 1);
  const hasFilters = ["client_id", "doc_type", "period", "q"].some((k) => params.get(k));

  return (
    <>
      <PageHeader
        title={t("Documents")}
        subtitle={t("Suivez le traitement et révisez les pièces de vos clients.")}
        actions={
          <Link to="/upload" className="btn primary">
            <Icon name="upload" size={16} /> {t("Importer")}
          </Link>
        }
      />
      {error && <Alert kind="error">{error}</Alert>}

      <SafeApproval clientId={params.get("client_id") ?? undefined} canApprove={canApprove} onDone={() => void reload()} />

      <Card padded={false}>
        <Tabs<StatusTab>
          value={currentTab}
          onChange={(v) => setFilter("status", TAB_STATUSES[v])}
          items={[
            { value: "", label: t("Tous"), count: count("") },
            { value: "to_review", label: t("À réviser"), count: count("to_review") },
            { value: "processing", label: t("En traitement"), count: count("processing") },
            { value: "approved", label: t("Approuvés"), count: count("approved") },
            { value: "exported", label: t("Exportés"), count: count("exported") },
            { value: "failed", label: t("Échecs"), count: count("failed") },
            { value: "rejected", label: t("Rejetés"), count: count("rejected") },
          ]}
        />
        <div className="toolbar">
          <form
            className="input-icon"
            style={{ flex: 1, minWidth: 200, maxWidth: 300 }}
            onSubmit={(e) => {
              e.preventDefault();
              setFilter("q", q);
            }}
          >
            <Icon name="search" size={16} />
            <input placeholder={t("Nom de fichier")} value={q} onChange={(e) => setQ(e.target.value)} style={{ width: "100%" }} />
          </form>
          <select value={params.get("client_id") ?? ""} onChange={(e) => setFilter("client_id", e.target.value)}>
            <option value="">{t("Tous les clients")}</option>
            {clients.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <select value={params.get("doc_type") ?? ""} onChange={(e) => setFilter("doc_type", e.target.value)}>
            <option value="">{t("Tous les types")}</option>
            {types.data?.map((ty) => (
              <option key={ty.code} value={ty.code}>
                {t(ty.label)}
              </option>
            ))}
          </select>
          <input type="month" value={params.get("period") ?? ""} onChange={(e) => setFilter("period", e.target.value)} />
          {hasFilters && (
            <button className="btn ghost sm" onClick={() => setParams(params.get("status") ? { status: params.get("status")! } : {})}>
              <Icon name="x" size={14} /> {t("Effacer les filtres")}
            </button>
          )}
          <div className="spacer" />
          <button
            className="btn ghost sm"
            onClick={() => {
              void reload();
              void stats.reload();
            }}
          >
            <Icon name="refresh" size={14} /> {t("Actualiser")}
          </button>
        </div>

        {data && data.items.length === 0 ? (
          <EmptyState
            icon={currentTab === "to_review" ? "check" : "inbox"}
            title={currentTab === "to_review" ? t("Tout est révisé") : t("Aucun document")}
            text={hasFilters ? t("Aucun document ne correspond à ces filtres.") : t("Les pièces importées apparaîtront ici.")}
            action={
              !hasFilters ? (
                <Link to="/upload" className="btn primary">
                  <Icon name="upload" size={16} /> {t("Importer")}
                </Link>
              ) : undefined
            }
          />
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t("Document")}</th>
                <th>{t("Client")}</th>
                <th>{t("Type")}</th>
                <th>{t("Confiance")}</th>
                <th>{t("Statut")}</th>
                <th className="num">{t("Importé le")}</th>
              </tr>
            </thead>
            {loading && !data ? (
              <SkeletonRows cols={6} />
            ) : (
              <tbody>
                {data?.items.map((d) => (
                  <tr key={d.id} className="clickable" onClick={() => navigate(`/documents/${d.id}`)}>
                    <td>
                      <div className="cell-main">
                        <div className="file-icon">
                          <Icon name={fileIcon(d.filename)} size={16} />
                        </div>
                        <div style={{ minWidth: 0 }}>
                          <div className="title">{d.filename}</div>
                          <div className="sub">
                            {d.source ? SOURCE_LABELS[d.source] ?? d.source : "—"} · {t("{n} page(s)", { n: d.pages })}
                            {d.duplicate_of && (
                              <span className="tag red" style={{ marginInlineStart: 6 }}>
                                {t("doublon")}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td>{d.client_name}</td>
                    <td>{d.doc_type_label ? t(d.doc_type_label) : <span className="muted">—</span>}</td>
                    <td>
                      <ConfidenceBadge value={d.confidence} />
                    </td>
                    <td>
                      <StatusBadge status={d.status} />
                    </td>
                    <td className="num muted">{formatDate(d.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        )}
        {data && data.total > data.size && (
          <div className="table-foot">
            <span>
              {t("{a}–{b} sur {total}", { a: (page - 1) * data.size + 1, b: Math.min(page * data.size, data.total), total: data.total })}
            </span>
            <div className="spacer" />
            <button className="btn sm" disabled={page <= 1} onClick={() => setFilter("page", String(page - 1))}>
              <Icon name="chevronLeft" size={14} /> {t("Précédent")}
            </button>
            <button className="btn sm" disabled={page * data.size >= data.total} onClick={() => setFilter("page", String(page + 1))}>
              {t("Suivant")} <Icon name="chevronRight" size={14} />
            </button>
          </div>
        )}
      </Card>
    </>
  );
}
