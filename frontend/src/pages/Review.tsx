import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, download, User } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Card, ConfidenceBadge, ConfirmModal, PageHeader, PromptModal, Spinner, StatusBadge } from "../components/ui";
import { useToast } from "../components/toast";
import { errorMessage } from "../hooks";
import { refreshCounters } from "../events";
import { centeredScrollTop, EntryLine, entryTotals, FIELD_LABELS, formatTND, orderFields, scaleBox } from "../format";
import { AI_MODE_HINTS, AI_MODE_LABELS, AI_MODES, AiMode, modeWarning } from "../workflow";
import { DocSummary } from "./Documents";
import { t, tm } from "../i18n";

interface FieldMeta {
  value: unknown;
  confidence: number;
  page: number | null;
  bbox: [number, number, number, number] | null;
  corrected?: boolean;
}

interface Entry {
  id?: string;
  journal: string;
  date: string;
  reference: string | null;
  label: string;
  lines: EntryLine[];
}

interface Detail extends DocSummary {
  client_tax_id: string | null;
  fields: Record<string, FieldMeta>;
  critical_fields: string[];
  field_order: string[];
  issues: { rule: string; severity: string; message: string; field: string | null }[];
  entries: Entry[];
  entry_edited: boolean;
  entry_manual?: boolean;
  reconciled_lines?: number;
  stuck?: boolean;
  model?: string | null;
  ai_mode_effective?: AiMode;
  mode_costs?: Record<AiMode, number>;
}

interface PageImg {
  page: number;
  url: string;
  width: number;
  height: number;
}

const LIST_FIELDS: Record<string, string[]> = {
  vat_breakdown: ["rate", "base", "amount"],
  lines: ["date", "label", "debit", "credit"],
};
const LIST_COL_CLASS: Record<string, string> = {
  date: "col-date", label: "col-label", debit: "col-amount", credit: "col-amount", base: "col-amount", amount: "col-amount", rate: "col-rate",
};
const LIST_COL_LABELS: Record<string, string> = {
  rate: t("Taux %"), base: t("Base HT"), amount: t("TVA"), date: t("Date"), label: t("Libellé"), debit: t("Débit"), credit: t("Crédit"),
};
const JOURNALS: Record<string, string> = { ACH: t("Achats"), VTE: t("Ventes"), BQ: t("Banque"), OD: t("Opérations diverses") };
const SOURCE_TEXT: Record<string, string> = {
  teif: t("Facture électronique El Fatoora : données lues directement du fichier XML, sans OCR."),
  tabular: t("Relevé CSV / Excel : opérations lues directement du fichier, sans OCR."),
};

const pending = (s?: string | null) => s === "uploaded" || s === "processing";
const isEmpty = (v: unknown) => v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0);

export default function Review({ user }: { user: User }) {
  const { id } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [doc, setDoc] = useState<Detail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [types, setTypes] = useState<{ code: string; label: string }[]>([]);
  const [pages, setPages] = useState<PageImg[]>([]);
  const [edits, setEdits] = useState<Record<string, unknown>>({});
  const [entries, setEntries] = useState<Entry[]>([]);
  const [entriesDirty, setEntriesDirty] = useState(false);
  const [active, setActive] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modal, setModal] = useState<"reject" | "force" | "reprocess" | null>(null);
  const [reMode, setReMode] = useState<AiMode>("auto");
  const [errorsToConfirm, setErrorsToConfirm] = useState<string[]>([]);
  const viewer = useRef<HTMLDivElement>(null);
  const statusRef = useRef<string | undefined>(undefined);
  const isManager = user.role !== "staff";
  const editable = doc?.status === "to_review";
  const dirty = Object.keys(edits).length > 0 || entriesDirty;

  const load = useCallback(async () => {
    const d = await api.get<Detail>(`/documents/${id}`);
    setDoc(d);
    setEntries(d.entries);
    setEdits({});
    setEntriesDirty(false);
    statusRef.current = d.status;
    return d;
  }, [id]);

  useEffect(() => {
    void api.get<{ code: string; label: string }[]>("/documents/meta/types").then(setTypes);
  }, []);

  useEffect(() => {
    const urls: string[] = [];
    let cancelled = false;
    setPages([]);
    setDoc(null);
    setLoadError(null);

    async function loadPages(d: Detail) {
      if (d.source === "teif" || d.source === "tabular") return;
      const imgs: PageImg[] = [];
      for (let p = 1; p <= d.pages; p++) {
        try {
          const url = URL.createObjectURL(await api.blob(`/documents/${id}/pages/${p}`));
          urls.push(url);
          const size = await new Promise<{ width: number; height: number }>((resolve) => {
            const img = new Image();
            img.onload = () => resolve({ width: img.naturalWidth, height: img.naturalHeight });
            img.src = url;
          });
          imgs.push({ page: p, url, ...size });
        } catch {
          break;
        }
      }
      if (!cancelled) setPages(imgs);
    }

    load()
      .then((d) => {
        if (!pending(d.status)) void loadPages(d);
      })
      .catch((e) => setLoadError(errorMessage(e)));
    const timer = setInterval(async () => {
      if (!pending(statusRef.current)) return;
      const d = await load();
      if (!pending(d.status)) {
        void loadPages(d);
        refreshCounters();
      }
    }, 3000);
    return () => {
      cancelled = true;
      clearInterval(timer);
      urls.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [id, load]);

  const fieldNames = useMemo(() => orderFields(Object.keys(doc?.fields ?? {}), doc?.field_order ?? []), [doc]);
  const valueOf = (name: string) => (name in edits ? edits[name] : doc?.fields[name]?.value);
  const fieldErrors = useMemo(() => {
    const set = new Set<string>();
    doc?.issues.forEach((i) => i.field && set.add(i.field.split(".")[0]));
    return set;
  }, [doc]);

  async function saveFields(docType?: string) {
    if (!doc) return;
    setBusy(true);
    try {
      const d = await api.patch<Detail>(`/documents/${doc.id}/fields`, { fields: edits, doc_type: docType });
      setDoc(d);
      setEntries(d.entries);
      setEdits({});
      setEntriesDirty(false);
      toast.success(docType ? t("Type modifié, contrôles relancés") : t("Corrections enregistrées, contrôles relancés"));
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveEntries() {
    if (!doc) return;
    setBusy(true);
    try {
      const d = await api.put<Detail>(`/documents/${doc.id}/entries`, { entries });
      setDoc(d);
      setEntries(d.entries);
      setEntriesDirty(false);
      toast.success(t("Écritures enregistrées"));
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function goNext() {
    const r = await api.get<{ id: string | null }>(`/documents/next-to-review?after=${id}`);
    if (r.id) navigate(`/documents/${r.id}`);
    else {
      toast.info(t("Plus aucun document à réviser"));
      navigate("/documents?status=to_review");
    }
  }

  async function approve(acknowledge = false) {
    if (!doc) return;
    if (dirty) {
      toast.error(t("Enregistrez d'abord vos modifications"));
      return;
    }
    setBusy(true);
    try {
      await api.post(`/documents/${doc.id}/approve`, { acknowledge_errors: acknowledge });
      toast.success(t("Document approuvé"));
      refreshCounters();
      setModal(null);
      await goNext();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setErrorsToConfirm(((e.detail as { errors?: string[] })?.errors ?? []).slice(0, 6));
        setModal("force");
      } else toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function reject(reason: string) {
    if (!doc) return;
    try {
      await api.post(`/documents/${doc.id}/reject`, { reason });
      setModal(null);
      toast.info(t("Document rejeté"));
      refreshCounters();
      await goNext();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function reprocess(mode?: AiMode) {
    if (!doc) return;
    setModal(null);
    try {
      await api.post(`/documents/${doc.id}/reprocess`, mode ? { mode } : {});
      toast.info(t("Document renvoyé en traitement"));
      refreshCounters([0, 5000, 15000]);
      await load();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  // Keyboard: Ctrl+Entrée = approuver et suivant, Alt+N = suivant, Ctrl+S = enregistrer
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (modal) return;
      if (e.ctrlKey && e.key === "Enter" && isManager && editable) {
        e.preventDefault();
        void approve();
      }
      if (e.altKey && (e.key === "n" || e.key === "N")) {
        e.preventDefault();
        void goNext();
      }
      if (e.ctrlKey && (e.key === "s" || e.key === "S") && editable) {
        e.preventDefault();
        if (Object.keys(edits).length) void saveFields();
        else if (entriesDirty) void saveEntries();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  function focusField(name: string) {
    setActive(name);
    const meta = doc?.fields[name];
    if (!meta?.page) return;
    // after the highlight is drawn: bring it to the middle of the viewer, wherever it is on the page
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        const box = viewer.current;
        if (!box) return;
        const target = box.querySelector<HTMLElement>(`[data-page="${meta.page}"] .highlight`) ?? box.querySelector<HTMLElement>(`[data-page="${meta.page}"]`);
        if (!target) return;
        const c = box.getBoundingClientRect();
        const r = target.getBoundingClientRect();
        box.scrollTo({ top: centeredScrollTop(box.scrollTop, c.top, c.height, r.top, r.height), behavior: "smooth" });
      }),
    );
  }

  if (loadError) return <Alert kind="error">{loadError}</Alert>;
  if (!doc) {
    return (
      <p className="muted row">
        <Spinner /> {t("Chargement du document…")}
      </p>
    );
  }
  const errors = doc.issues.filter((i) => i.severity === "error");
  const warnings = doc.issues.filter((i) => i.severity === "warning");
  const activeMeta = active ? doc.fields[active] : null;
  const visibleFields = fieldNames.filter((n) => !(n in LIST_FIELDS) || n === "vat_breakdown" || doc.doc_type === "bank_statement");

  return (
    <>
      <PageHeader
        back={{ to: "/documents", label: t("Documents") }}
        title={doc.filename}
        subtitle={
          <span className="row" style={{ gap: 8 }}>
            <StatusBadge status={doc.status} />
            {doc.doc_type_label && <span className="tag indigo">{t(doc.doc_type_label)}</span>}
            <span className="muted">{doc.client_name}</span>
            {doc.confidence !== null && <ConfidenceBadge value={doc.confidence} />}
            {doc.model && doc.model !== "fake" && (
              <span className="muted small" title={t("Modèle utilisé")}>
                <Icon name="sparkles" size={12} /> {doc.model.replace(/^claude-/, "").replace(/-(\d)-(\d)$/, " $1.$2")}
              </span>
            )}
          </span>
        }
        actions={
          <button className="btn" onClick={() => void download(`/documents/${doc.id}/file`, doc.filename)}>
            <Icon name="exports" size={16} /> {t("Original")}
          </button>
        }
      />

      {pending(doc.status) && !doc.stuck && (
        <Alert kind="info">
          <span className="row" style={{ gap: 8 }}>
            <Spinner size={14} /> {t("Traitement en cours… cette page se met à jour automatiquement.")}
          </span>
        </Alert>
      )}
      {pending(doc.status) && doc.stuck && (
        <Alert kind="warning">
          <span className="row" style={{ gap: 10 }}>
            <span style={{ flex: 1 }}>
              {t("Le traitement est bloqué depuis plus de 10 minutes. Vous pouvez relancer : les crédits réservés sont remboursés.")}
            </span>
            {isManager && (
              <button className="btn sm" onClick={() => void reprocess()}>
                <Icon name="refresh" size={14} /> {t("Relancer le traitement")}
              </button>
            )}
          </span>
        </Alert>
      )}
      {doc.status === "failed" && <Alert kind="error">{tm(doc.error ?? "")}</Alert>}
      {doc.status === "rejected" && doc.error && <Alert kind="warning">{t("Rejeté : {reason}", { reason: doc.error })}</Alert>}

      <div className="review">
        <div className="viewer" ref={viewer}>
          <div className="viewer-bar">
            <Icon name="file" size={14} /> {t("{n} page(s)", { n: doc.pages })}
            {active && activeMeta?.bbox && (
              <span className="tag amber" style={{ marginInlineStart: "auto" }}>
                {t("{field} surligné", { field: FIELD_LABELS[active] ?? active })}
              </span>
            )}
          </div>
          {pages.length === 0 && (
            <div className="viewer-empty">
              <Icon name={doc.source === "teif" ? "code" : doc.source === "tabular" ? "sheet" : "image"} size={34} />
              <p>{SOURCE_TEXT[doc.source ?? ""] ?? (pending(doc.status) ? t("Aperçu en préparation…") : t("Aperçu indisponible."))}</p>
            </div>
          )}
          {pages.map((p) => (
            <PageView key={p.page} img={p} highlight={activeMeta?.page === p.page ? activeMeta.bbox : null} />
          ))}
        </div>

        <div>
          {errors.map((i, k) => (
            <div key={`e${k}`} className={`alert error ${i.field ? "clickable" : ""}`} onClick={() => i.field && focusField(i.field.split(".")[0])}>
              <Icon name="alert" size={16} />
              <div>{tm(i.message)}</div>
            </div>
          ))}
          {warnings.map((i, k) => (
            <Alert key={`w${k}`} kind="warning">
              {tm(i.message)}
            </Alert>
          ))}
          {editable && errors.length === 0 && warnings.length === 0 && (
            <Alert kind="success">{t("Tous les contrôles sont passés. Vérifiez les champs marqués * puis approuvez.")}</Alert>
          )}

          <Card
            title={t("Données extraites")}
            icon="sparkles"
            actions={
              <select disabled={!editable || busy} value={doc.doc_type ?? ""} onChange={(e) => void saveFields(e.target.value)} title={t("Changer le type relance les contrôles")}>
                {types.map((ty) => (
                  <option key={ty.code} value={ty.code}>
                    {t(ty.label)}
                  </option>
                ))}
              </select>
            }
          >
            {visibleFields.map((name) =>
              name in LIST_FIELDS ? (
                <ListField
                  key={name}
                  name={name}
                  rows={(valueOf(name) as Record<string, unknown>[]) ?? []}
                  cols={LIST_FIELDS[name]}
                  disabled={!editable}
                  onChange={(rows) => setEdits({ ...edits, [name]: rows })}
                />
              ) : (
                <div key={name} className={`field ${active === name ? "active" : ""}`}>
                  <span className="name">
                    {FIELD_LABELS[name] ?? name}
                    {doc.critical_fields.includes(name) && <span className="req">*</span>}
                  </span>
                  <input
                    disabled={!editable}
                    className={[
                      doc.fields[name]?.corrected || name in edits ? "corrected" : "",
                      fieldErrors.has(name) ? "has-error" : "",
                    ].join(" ")}
                    value={Array.isArray(valueOf(name)) ? (valueOf(name) as string[]).join(", ") : String(valueOf(name) ?? "")}
                    onFocus={() => focusField(name)}
                    onChange={(e) =>
                      setEdits({
                        ...edits,
                        [name]: Array.isArray(doc.fields[name]?.value)
                          ? e.target.value.split(",").map((x) => x.trim()).filter(Boolean)
                          : e.target.value,
                      })
                    }
                  />
                  {isEmpty(valueOf(name)) && !fieldErrors.has(name) && !doc.critical_fields.includes(name) ? (
                    <span className="confidence absent" title={t("Absent du document")}>
                      —
                    </span>
                  ) : (
                    <ConfidenceBadge value={doc.fields[name]?.confidence ?? 0} />
                  )}
                </div>
              ),
            )}
            {editable && (
              <div className="row" style={{ marginTop: 12 }}>
                <span className="muted small">{t("* champ toujours à vérifier · Ctrl+S pour enregistrer")}</span>
                <div className="spacer" />
                {Object.keys(edits).length > 0 && (
                  <button className="btn ghost sm" onClick={() => setEdits({})}>
                    {t("Annuler")}
                  </button>
                )}
                <button className="btn primary sm" disabled={busy || Object.keys(edits).length === 0} onClick={() => saveFields()}>
                  <Icon name="check" size={14} /> {t("Enregistrer les corrections")}
                </button>
              </div>
            )}
          </Card>

          <Card
            title={t("Écritures proposées")}
            icon="receipt"
            className="mt"
            actions={
              doc.entry_manual || doc.reconciled_lines ? (
                <span className="row" style={{ gap: 6 }}>
                  {!!doc.reconciled_lines && (
                    <span className="tag green">
                      <Icon name="link" size={12} /> {t("{n} rapprochée(s)", { n: doc.reconciled_lines })}
                    </span>
                  )}
                  {doc.entry_manual && <span className="tag indigo">{t("modifiées à la main")}</span>}
                </span>
              ) : undefined
            }
          >
            {entries.length === 0 && <p className="muted">{t("Aucune écriture pour l'instant.")}</p>}
            {entries.map((e, ei) => (
              <EntryEditor
                key={ei}
                entry={e}
                disabled={!editable}
                onChange={(ne) => {
                  setEntries(entries.map((x, i) => (i === ei ? ne : x)));
                  setEntriesDirty(true);
                }}
              />
            ))}
            {editable && entriesDirty && (
              <div className="row" style={{ marginTop: 10 }}>
                <div className="spacer" />
                <button
                  className="btn ghost sm"
                  onClick={() => {
                    setEntries(doc.entries);
                    setEntriesDirty(false);
                  }}
                >
                  {t("Annuler")}
                </button>
                <button className="btn primary sm" disabled={busy} onClick={saveEntries}>
                  <Icon name="check" size={14} /> {t("Enregistrer les écritures")}
                </button>
              </div>
            )}
          </Card>

          <div className="sticky-actions">
            {isManager && (doc.status === "failed" || doc.status === "to_review" || doc.status === "rejected") && (
              <button
                className="btn"
                onClick={() => {
                  setReMode(doc.ai_mode_effective ?? "auto");
                  setModal("reprocess");
                }}
              >
                <Icon name="refresh" size={16} /> {t("Retraiter")}
              </button>
            )}
            {isManager && editable && (
              <button className="btn danger" onClick={() => setModal("reject")}>
                <Icon name="x" size={16} /> {t("Rejeter")}
              </button>
            )}
            <div className="spacer" />
            <button className="btn ghost" onClick={() => void goNext()}>
              {t("Suivant")} <span className="kbd">Alt+N</span>
            </button>
            {isManager && editable && (
              <button className="btn success" disabled={busy} onClick={() => void approve()}>
                {busy ? <Spinner /> : <Icon name="check" size={16} />} {t("Approuver et suivant")} <span className="kbd">Ctrl+↵</span>
              </button>
            )}
          </div>
        </div>
      </div>

      <ConfirmModal
        open={modal === "reprocess"}
        title={t("Retraiter ce document")}
        confirmLabel={t("Retraiter")}
        onClose={() => setModal(null)}
        onConfirm={() => void reprocess(reMode)}
        text={
          <div className="stack">
            <p style={{ margin: 0 }}>{t("Choisissez le niveau d'intelligence artificielle pour cette lecture :")}</p>
            {AI_MODES.map((m) => (
              <label key={m} className={`mode-option ${reMode === m ? "on" : ""}`}>
                <input type="radio" name="mode" checked={reMode === m} onChange={() => setReMode(m)} />
                <span style={{ flex: 1 }}>
                  <strong>{AI_MODE_LABELS[m]}</strong>
                  <span className="muted small" style={{ display: "block" }}>
                    {AI_MODE_HINTS[m]}
                  </span>
                </span>
                {doc.mode_costs && <span className="tag">{t("{n} crédit(s)", { n: doc.mode_costs[m] })}</span>}
              </label>
            ))}
            {doc.mode_costs && modeWarning(reMode, { auto: doc.mode_costs.auto || 1, precise: doc.mode_costs.precise, maximum: doc.mode_costs.maximum }) && (
              <Alert kind="warning">{modeWarning(reMode, { auto: doc.mode_costs.auto || 1, precise: doc.mode_costs.precise, maximum: doc.mode_costs.maximum })}</Alert>
            )}
          </div>
        }
      />
      <PromptModal
        open={modal === "reject"}
        title={t("Rejeter ce document")}
        label={t("Motif du rejet (visible dans le journal d'audit)")}
        confirmLabel={t("Rejeter")}
        danger
        onClose={() => setModal(null)}
        onConfirm={(reason) => void reject(reason)}
      />
      <ConfirmModal
        open={modal === "force"}
        title={t("Approuver malgré les erreurs ?")}
        danger
        confirmLabel={t("Approuver quand même")}
        onClose={() => setModal(null)}
        onConfirm={() => void approve(true)}
        text={
          <>
            <p style={{ marginTop: 0 }}>{t("Ces contrôles ne sont pas passés :")}</p>
            <ul>
              {errorsToConfirm.map((m) => (
                <li key={m}>{tm(m)}</li>
              ))}
            </ul>
            <p className="muted small">{t("Votre décision sera enregistrée dans le journal d'audit.")}</p>
          </>
        }
      />
    </>
  );
}

function PageView({ img, highlight }: { img: PageImg; highlight: [number, number, number, number] | null }) {
  const ref = useRef<HTMLImageElement>(null);
  const [shown, setShown] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const obs = new ResizeObserver(() => setShown({ width: el.clientWidth, height: el.clientHeight }));
    obs.observe(el);
    return () => obs.disconnect();
  }, []);
  const box = highlight && shown.width ? scaleBox(highlight, img, shown) : null;
  return (
    <div className="page" data-page={img.page}>
      <img ref={ref} src={img.url} alt={t("Page {n}", { n: img.page })} />
      {box && <div className="highlight" style={box} />}
    </div>
  );
}

function ListField({
  name,
  rows,
  cols,
  disabled,
  onChange,
}: {
  name: string;
  rows: Record<string, unknown>[];
  cols: string[];
  disabled: boolean;
  onChange: (rows: Record<string, unknown>[]) => void;
}) {
  const set = (i: number, c: string, v: string) =>
    onChange(rows.map((r, k) => (k === i ? { ...r, [c]: c === "rate" ? (v === "" ? null : Number(v)) : v } : r)));
  return (
    <div style={{ margin: "10px 0" }}>
      <div className="row" style={{ marginBottom: 4 }}>
        <span className="field-label">{FIELD_LABELS[name] ?? name}</span>
        <span className="muted small">({rows.length})</span>
      </div>
      <table className="mini-table">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c} className={LIST_COL_CLASS[c]}>
                {LIST_COL_LABELS[c] ?? c}
              </th>
            ))}
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {cols.map((c) => (
                <td key={c} className={LIST_COL_CLASS[c]}>
                  <input
                    disabled={disabled}
                    title={String(r[c] ?? "")}
                    className={c === "debit" || c === "credit" || c === "base" || c === "amount" ? "num" : ""}
                    value={String(r[c] ?? "")}
                    onChange={(e) => set(i, c, e.target.value)}
                  />
                </td>
              ))}
              <td style={{ width: 34 }}>
                {!disabled && (
                  <button className="icon-btn danger" onClick={() => onChange(rows.filter((_, k) => k !== i))} aria-label={t("Supprimer")}>
                    <Icon name="x" size={14} />
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!disabled && (
        <button className="btn ghost sm" onClick={() => onChange([...rows, Object.fromEntries(cols.map((c) => [c, ""]))])}>
          <Icon name="plus" size={14} /> {t("Ajouter une ligne")}
        </button>
      )}
    </div>
  );
}

function EntryEditor({ entry, disabled, onChange }: { entry: Entry; disabled: boolean; onChange: (e: Entry) => void }) {
  const totals = entryTotals(entry.lines);
  const setLine = (i: number, k: keyof EntryLine, v: string) =>
    onChange({ ...entry, lines: entry.lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)) });
  return (
    <div style={{ marginBottom: 14 }}>
      <div className="entry-head">
        <span className="tag indigo">{JOURNALS[entry.journal] ?? entry.journal}</span>
        <span>
          <Icon name="calendar" size={13} /> {entry.date}
        </span>
        {entry.reference && <span className="mono">{entry.reference}</span>}
        <span className="muted" style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {entry.label}
        </span>
        {totals.balanced ? (
          <span className="tag green">
            <Icon name="check" size={12} /> {t("Équilibrée")}
          </span>
        ) : (
          <span className="tag red">
            <Icon name="alert" size={12} /> {t("Déséquilibrée")}
          </span>
        )}
      </div>
      <table className="mini-table">
        <thead>
          <tr>
            <th style={{ width: 96 }}>{t("Compte")}</th>
            <th>{t("Libellé")}</th>
            <th className="num" style={{ width: 112 }}>
              {t("Débit")}
            </th>
            <th className="num" style={{ width: 112 }}>
              {t("Crédit")}
            </th>
            <th />
          </tr>
        </thead>
        <tbody>
          {entry.lines.map((l, i) => (
            <tr key={i}>
              <td>
                <input className="mono" disabled={disabled} value={l.account} onChange={(e) => setLine(i, "account", e.target.value)} />
              </td>
              <td>
                <input disabled={disabled} value={l.label} onChange={(e) => setLine(i, "label", e.target.value)} />
              </td>
              <td>
                <input
                  className="num"
                  disabled={disabled}
                  value={Number(l.debit) ? l.debit : ""}
                  onChange={(e) => setLine(i, "debit", e.target.value)}
                />
              </td>
              <td>
                <input
                  className="num"
                  disabled={disabled}
                  value={Number(l.credit) ? l.credit : ""}
                  onChange={(e) => setLine(i, "credit", e.target.value)}
                />
              </td>
              <td style={{ width: 34 }}>
                {!disabled && (
                  <button
                    className="icon-btn danger"
                    onClick={() => onChange({ ...entry, lines: entry.lines.filter((_, j) => j !== i) })}
                    aria-label={t("Supprimer la ligne")}
                  >
                    <Icon name="x" size={14} />
                  </button>
                )}
              </td>
            </tr>
          ))}
          <tr>
            <td colSpan={2}>
              {!disabled && (
                <button
                  className="btn ghost sm"
                  onClick={() => onChange({ ...entry, lines: [...entry.lines, { account: "", label: entry.label, debit: "0", credit: "0" }] })}
                >
                  <Icon name="plus" size={14} /> {t("Ligne")}
                </button>
              )}
            </td>
            <td className="num totals">{formatTND(totals.debit)}</td>
            <td className="num totals">{formatTND(totals.credit)}</td>
            <td />
          </tr>
        </tbody>
      </table>
    </div>
  );
}
