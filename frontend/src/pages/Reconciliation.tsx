import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Card, EmptyState, Modal, PageHeader, Spinner, StatCard, Tabs } from "../components/ui";
import { useToast } from "../components/toast";
import { refreshCounters } from "../events";
import { formatDate, formatTND } from "../format";
import { t, tm } from "../i18n";
import { errorMessage, useApi } from "../hooks";
import { ClientRow } from "./Clients";

interface DocRef {
  document_id: string;
  filename: string;
  doc_type_label: string;
  number: string | null;
  partner: string | null;
  date: string | null;
  amount: string;
  expected_amount?: string;
  direction?: string;
  score?: number;
  reasons?: string[];
  auto?: boolean;
}

interface Operation {
  document_id: string;
  filename: string;
  index: number;
  date: string;
  label: string;
  amount: string;
  direction: "in" | "out";
  status: "matched" | "suggested" | "unmatched";
  match: DocRef | null;
  suggestion: DocRef | null;
  locked?: boolean;
}

interface Overview {
  client: { id: string; name: string };
  summary: {
    operations: number;
    matched: number;
    suggested: number;
    unmatched: number;
    matched_amount: string;
    total_amount: string;
    auto_ready: number;
  };
  operations: Operation[];
  open_items: DocRef[];
}

type Filter = "all" | "suggested" | "unmatched" | "matched";

export default function Reconciliation({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const clients = useApi<ClientRow[]>("/clients");
  const clientId = params.get("client_id") ?? "";
  const period = params.get("period") ?? "";
  const [filter, setFilter] = useState<Filter>("all");
  const [busy, setBusy] = useState<string | null>(null);
  const [linking, setLinking] = useState<Operation | null>(null);
  const toast = useToast();
  const canEdit = user.role !== "staff";
  const { data, error, loading, reload } = useApi<Overview>(
    clientId ? `/reconciliation/${clientId}${period ? `?period=${period}` : ""}` : null,
  );

  useEffect(() => {
    if (!clientId && clients.data?.length) setParams({ client_id: clients.data[0].id });
  }, [clientId, clients.data, setParams]);

  function set(key: string, value: string) {
    const p = new URLSearchParams(params);
    if (value) p.set(key, value);
    else p.delete(key);
    setParams(p);
  }

  async function run<R>(key: string, fn: () => Promise<R>, success: string | ((r: R) => string)) {
    setBusy(key);
    try {
      const r = await fn();
      toast.success(typeof success === "function" ? success(r) : success);
      await reload();
      refreshCounters();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  const accept = (o: Operation, target: string) =>
    run(
      `${o.document_id}-${o.index}`,
      () => api.post(`/reconciliation/${clientId}/match`, { bank_document_id: o.document_id, line_index: o.index, target_document_id: target }),
      t("Rapprochement validé"),
    );
  const undo = (o: Operation) =>
    run(
      `${o.document_id}-${o.index}`,
      () =>
        api.post(`/reconciliation/${clientId}/unmatch`, {
          bank_document_id: o.document_id,
          line_index: o.index,
          target_document_id: o.match!.document_id,
        }),
      t("Rapprochement annulé"),
    );
  const autoMatch = () =>
    run(
      "auto",
      () => api.post<{ matched: number }>(`/reconciliation/${clientId}/auto${period ? `?period=${period}` : ""}`),
      (r) =>
        r.matched
          ? t("{n} rapprochement(s) sûr(s) validé(s) automatiquement", { n: r.matched })
          : t("Aucune suggestion assez sûre pour une validation automatique"),
    );

  const rows = useMemo(() => (data?.operations ?? []).filter((o) => filter === "all" || o.status === filter), [data, filter]);
  const s = data?.summary;
  const pct = s && s.operations ? Math.round((s.matched / s.operations) * 100) : 0;

  return (
    <>
      <PageHeader
        title={t("Rapprochement bancaire")}
        subtitle={t("FINITY associe chaque opération du relevé à sa facture. Vous validez, le compte d'attente 471 est remplacé automatiquement.")}
        actions={
          canEdit &&
          !!s?.auto_ready && (
            <button className="btn primary" disabled={busy === "auto"} onClick={autoMatch}>
              {busy === "auto" ? <Spinner /> : <Icon name="sparkles" size={16} />}
              {s.auto_ready === 1 ? t("Valider 1 rapprochement sûr") : t("Valider les {n} rapprochements sûrs", { n: s.auto_ready })}
            </button>
          )
        }
      />

      <Card>
        <div className="form-grid">
          <label className="field-label">
            {t("Client")}
            <select value={clientId} onChange={(e) => set("client_id", e.target.value)}>
              {clients.data?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            {t("Période")}
            <input type="month" value={period} onChange={(e) => set("period", e.target.value)} />
          </label>
        </div>
      </Card>

      {error && <Alert kind="error">{error}</Alert>}

      {s && (
        <>
          <div className="recon-hero mt">
            <div className="ring" style={{ background: `conic-gradient(var(--green) ${pct}%, var(--line) 0)` }}>
              <span>{pct}%</span>
            </div>
            <div style={{ flex: 1, minWidth: 220 }}>
              <h2>{t("{a} sur {b} opérations rapprochées", { a: s.matched, b: s.operations })}</h2>
              <p className="muted" style={{ margin: "6px 0 0" }}>
                {formatTND(s.matched_amount)} / {formatTND(s.total_amount)} {t("DT")}
              </p>
            </div>
          </div>
          <div className="grid-auto mt">
            <StatCard label={t("Rapprochées")} value={s.matched} icon="check" tone="green" />
            <StatCard label={t("Suggestions à valider")} value={s.suggested} icon="sparkles" tone="indigo" />
            <StatCard label={t("Sans correspondance")} value={s.unmatched} icon="alert" tone="amber" />
          </div>
        </>
      )}

      <Card padded={false} className="mt">
        <Tabs<Filter>
          value={filter}
          onChange={setFilter}
          items={[
            { value: "all", label: t("Toutes"), count: s?.operations },
            { value: "suggested", label: t("À valider"), count: s?.suggested },
            { value: "unmatched", label: t("Sans correspondance"), count: s?.unmatched },
            { value: "matched", label: t("Rapprochées"), count: s?.matched },
          ]}
        />
        {loading && !data ? (
          <div className="empty">
            <Spinner size={22} />
          </div>
        ) : !data || data.operations.length === 0 ? (
          <EmptyState
            icon="bank"
            title={t("Aucune opération bancaire")}
            text={t("Importez le relevé bancaire de ce client (CSV, Excel ou PDF) pour commencer le rapprochement.")}
            action={
              <Link to={`/upload?client_id=${clientId}`} className="btn primary">
                <Icon name="upload" size={16} /> {t("Importer")}
              </Link>
            }
          />
        ) : (
          <div className="recon-list">
            {rows.map((o) => {
              const key = `${o.document_id}-${o.index}`;
              const ref = o.match ?? o.suggestion;
              return (
                <div key={key} className={`recon-row ${o.status} ${o.locked ? "locked" : ""}`}>
                  <div className={`flow ${o.direction}`}>
                    <Icon name={o.direction === "in" ? "arrowDownLeft" : "arrowUpRight"} size={16} />
                  </div>
                  <div className="recon-op">
                    <div className="title">{o.label || t("Opération bancaire")}</div>
                    <div className="sub">
                      {formatDate(o.date)} · {o.filename}
                    </div>
                  </div>
                  <div className={`recon-amount ${o.direction}`}>
                    {o.direction === "in" ? "+" : "−"} {formatTND(o.amount)}
                  </div>
                  <div className="recon-link">
                    <Icon name={o.status === "matched" ? "link" : o.status === "suggested" ? "sparkles" : "unlink"} size={16} />
                  </div>
                  <div className="recon-target">
                    {ref ? (
                      <Link to={`/documents/${ref.document_id}`} className="doc-chip">
                        <span className="title">
                          {t(ref.doc_type_label)} {ref.number ?? ""}
                        </span>
                        <span className="sub">
                          {ref.partner ?? "—"} · {formatTND(ref.expected_amount ?? ref.amount)} {t("DT")}
                        </span>
                        {o.status === "suggested" && ref.reasons && (
                          <span className="reasons">
                            {ref.reasons.map((r) => (
                              <span key={r} className="tag">
                                {tm(r)}
                              </span>
                            ))}
                          </span>
                        )}
                      </Link>
                    ) : (
                      <span className="muted small">{t("Aucun document correspondant")}</span>
                    )}
                  </div>
                  <div className="recon-actions">
                    {o.status === "suggested" && ref?.score !== undefined && (
                      <span className={`score ${ref.score >= 90 ? "high" : ref.score >= 70 ? "medium" : "low"}`}>{ref.score}</span>
                    )}
                    {o.status === "matched" && o.match?.auto && <span className="tag indigo">{t("auto")}</span>}
                    {o.locked && (
                      <span className="tag" title={t("Ce relevé est déjà exporté : son journal de banque ne peut plus changer")}>
                        <Icon name="lock" size={12} /> {t("Exporté")}
                      </span>
                    )}
                    {canEdit && !o.locked && o.status === "suggested" && (
                      <button className="btn success sm" disabled={busy === key} onClick={() => void accept(o, o.suggestion!.document_id)}>
                        <Icon name="check" size={14} /> {t("Valider")}
                      </button>
                    )}
                    {canEdit && !o.locked && o.status !== "matched" && (
                      <button className="btn sm" disabled={busy === key} onClick={() => setLinking(o)}>
                        <Icon name="link" size={14} /> {o.status === "suggested" ? t("Autre…") : t("Associer…")}
                      </button>
                    )}
                    {canEdit && !o.locked && o.status === "matched" && (
                      <button className="btn ghost sm" disabled={busy === key} onClick={() => void undo(o)}>
                        <Icon name="unlink" size={14} /> {t("Annuler")}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
            {rows.length === 0 && <EmptyState icon="check" title={t("Rien dans cette liste")} />}
          </div>
        )}
      </Card>

      <LinkModal
        op={linking}
        items={data?.open_items ?? []}
        onClose={() => setLinking(null)}
        onPick={(doc) => {
          const o = linking!;
          setLinking(null);
          void accept(o, doc);
        }}
      />
    </>
  );
}

function LinkModal({
  op,
  items,
  onClose,
  onPick,
}: {
  op: Operation | null;
  items: DocRef[];
  onClose: () => void;
  onPick: (documentId: string) => void;
}) {
  const [q, setQ] = useState("");
  useEffect(() => setQ(""), [op]);
  if (!op) return null;
  const amount = Number(op.amount);
  const list = items
    .filter((i) => i.direction === op.direction)
    .filter((i) => !q || `${i.number ?? ""} ${i.partner ?? ""} ${i.filename}`.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => Math.abs(Number(a.expected_amount) - amount) - Math.abs(Number(b.expected_amount) - amount))
    .slice(0, 30);
  return (
    <Modal open title={t("Associer l'opération à un document")} onClose={onClose}>
      <div className="stack">
        <div className="alert info" style={{ margin: 0 }}>
          <Icon name="bank" size={16} />
          <div>
            <strong>{op.label}</strong> · {formatDate(op.date)} · {op.direction === "in" ? "+" : "−"}
            {formatTND(op.amount)} {t("DT")}
          </div>
        </div>
        <div className="input-icon">
          <Icon name="search" size={16} />
          <input autoFocus placeholder={t("N° ou fournisseur")} value={q} onChange={(e) => setQ(e.target.value)} style={{ width: "100%" }} />
        </div>
        <div className="pick-list">
          {list.length === 0 && <p className="muted">{t("Aucun document ouvert dans ce sens (paiement / encaissement).")}</p>}
          {list.map((i) => (
            <button key={i.document_id} className="pick" onClick={() => onPick(i.document_id)}>
              <span>
                <strong>
                  {t(i.doc_type_label)} {i.number ?? ""}
                </strong>
                <span className="muted small">
                  {" "}
                  · {i.partner ?? "—"} · {i.date ?? ""}
                </span>
              </span>
              <span className={Math.abs(Number(i.expected_amount) - amount) < 0.01 ? "tag green" : "tag"}>
                {formatTND(i.expected_amount ?? i.amount)} {t("DT")}
              </span>
            </button>
          ))}
        </div>
      </div>
    </Modal>
  );
}
