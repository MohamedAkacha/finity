import { useState } from "react";
import { api } from "../api";
import { refreshCounters } from "../events";
import { errorMessage, useApi } from "../hooks";
import { t } from "../i18n";
import { DocSummary } from "../pages/Documents";
import { fileIcon, Icon } from "./Icon";
import { useToast } from "./toast";
import { ConfidenceBadge, Modal } from "./ui";

/** Banner + dialog: approve together the documents that passed every check with high confidence. */
export function SafeApproval({ clientId, canApprove, onDone }: { clientId?: string; canApprove: boolean; onDone?: () => void }) {
  const { data, reload } = useApi<{ count: number; items: DocSummary[] }>(
    `/workflow/safe${clientId ? `?client_id=${clientId}` : ""}`,
    [clientId],
  );
  const [open, setOpen] = useState(false);
  const [unchecked, setUnchecked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  if (!data || data.count === 0 || !canApprove) return null;
  const chosen = data.items.filter((d) => !unchecked.has(d.id));

  async function approve() {
    setBusy(true);
    try {
      const r = await api.post<{ approved: number; skipped: number }>("/workflow/approve-safe", { ids: chosen.map((d) => d.id) });
      toast.success(t("{n} document(s) approuvé(s)", { n: r.approved }));
      if (r.skipped) toast.info(t("{n} document(s) ont changé entre-temps : à revoir un par un", { n: r.skipped }));
      setOpen(false);
      setUnchecked(new Set());
      refreshCounters();
      await reload();
      onDone?.();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="safe-banner">
        <div className="safe-icon">
          <Icon name="sparkles" size={18} />
        </div>
        <div style={{ flex: 1 }}>
          <strong>{t("{n} document(s) prêt(s) à approuver d'un coup", { n: data.count })}</strong>
          <div className="muted small">{t("Tous les contrôles sont passés, confiance ≥ 95 %, aucun doublon ni avertissement.")}</div>
        </div>
        <button className="btn success" onClick={() => setOpen(true)}>
          <Icon name="check" size={16} /> {t("Examiner et approuver")}
        </button>
      </div>

      <Modal
        open={open}
        title={t("Approbation groupée")}
        onClose={() => setOpen(false)}
        footer={
          <>
            <button className="btn ghost" onClick={() => setOpen(false)}>
              {t("Annuler")}
            </button>
            <button className="btn success" disabled={busy || chosen.length === 0} onClick={() => void approve()}>
              <Icon name="check" size={16} /> {t("Approuver {n} document(s)", { n: chosen.length })}
            </button>
          </>
        }
      >
        <p className="muted" style={{ marginTop: 0 }}>
          {t("Décochez ce que vous préférez ouvrir avant. Chaque approbation est enregistrée dans le journal d'audit.")}
        </p>
        <div className="pick-list">
          {data.items.map((d) => (
            <label key={d.id} className="pick">
              <input
                type="checkbox"
                checked={!unchecked.has(d.id)}
                onChange={(e) => {
                  const next = new Set(unchecked);
                  if (e.target.checked) next.delete(d.id);
                  else next.add(d.id);
                  setUnchecked(next);
                }}
              />
              <Icon name={fileIcon(d.filename)} size={16} />
              <span style={{ flex: 1, minWidth: 0 }}>
                <span className="title" style={{ display: "block", fontWeight: 600 }}>
                  {d.filename}
                </span>
                <span className="muted small">
                  {d.client_name} · {d.doc_type_label ? t(d.doc_type_label) : ""}
                </span>
              </span>
              <ConfidenceBadge value={d.confidence} />
            </label>
          ))}
        </div>
      </Modal>
    </>
  );
}
