import { useState } from "react";
import { Card, EmptyState, PageHeader, Spinner } from "../components/ui";
import { FIELD_LABELS } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";

interface ModelQuality {
  model: string;
  documents: number;
  documents_without_correction: number;
  fields: number;
  corrected: number;
  accuracy: number | null;
  by_type: { doc_type: string; documents: number; fields: number; corrected: number; accuracy: number | null }[];
  most_corrected: { field: string; corrected: number; total: number }[];
}

const TYPE_LABELS: Record<string, string> = {
  invoice: t("Facture"),
  credit_note: t("Avoir"),
  withholding: t("Certificat de retenue à la source"),
  bank_statement: t("Extrait bancaire"),
  utility_bill: t("Facture STEG / SONEDE / Télécom"),
  receipt: t("Reçu / ticket de caisse"),
};

const pct = (v: number | null) => (v === null ? "—" : `${Math.round(v * 1000) / 10}%`);

export default function Quality() {
  const [days, setDays] = useState(90);
  const { data, loading } = useApi<{ models: ModelQuality[] }>(`/stats/quality?days=${days}`, [days]);

  return (
    <>
      <PageHeader
        title={t("Qualité de l'IA")}
        subtitle={t("Part des champs que vos comptables n'ont pas eu à corriger avant d'approuver, par modèle.")}
        actions={
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={30}>{t("30 derniers jours")}</option>
            <option value={90}>{t("90 derniers jours")}</option>
            <option value={365}>{t("12 derniers mois")}</option>
          </select>
        }
      />

      {loading && !data ? (
        <div className="empty">
          <Spinner size={22} />
        </div>
      ) : !data || data.models.length === 0 ? (
        <Card>
          <EmptyState
            icon="sparkles"
            title={t("Pas encore de mesure")}
            text={t("La qualité se calcule sur les PDF et photos approuvés (les XML et relevés Excel ne passent pas par l'IA).")}
          />
        </Card>
      ) : (
        <div className="stack">
          {data.models.map((m) => (
            <Card key={m.model} title={m.model} icon="sparkles">
              <div className="quality-head">
                <div
                  className="ring"
                  style={{ background: `conic-gradient(var(--green) ${(m.accuracy ?? 0) * 100}%, var(--line) 0)` }}
                >
                  <span style={{ fontSize: 16 }}>{pct(m.accuracy)}</span>
                </div>
                <div className="quality-stats">
                  <div>
                    <div className="stat-value">{m.documents}</div>
                    <div className="muted small">{t("documents approuvés")}</div>
                  </div>
                  <div>
                    <div className="stat-value">{pct(m.documents ? m.documents_without_correction / m.documents : null)}</div>
                    <div className="muted small">{t("sans aucune correction")}</div>
                  </div>
                  <div>
                    <div className="stat-value">{m.corrected}</div>
                    <div className="muted small">{t("champs corrigés sur {n}", { n: m.fields })}</div>
                  </div>
                </div>
              </div>
              <div className="grid-2 mt">
                <div>
                  <h3 style={{ marginBottom: 8 }}>{t("Par type de document")}</h3>
                  <table className="report">
                    <tbody>
                      {m.by_type.map((b) => (
                        <tr key={b.doc_type}>
                          <td>{TYPE_LABELS[b.doc_type] ?? b.doc_type}</td>
                          <td className="num muted">{t("{n} doc.", { n: b.documents })}</td>
                          <td className="num">
                            <strong>{pct(b.accuracy)}</strong>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div>
                  <h3 style={{ marginBottom: 8 }}>{t("Champs les plus corrigés")}</h3>
                  {m.most_corrected.length === 0 ? (
                    <p className="muted">{t("Aucune correction : parfait.")}</p>
                  ) : (
                    <table className="report">
                      <tbody>
                        {m.most_corrected.map((f) => (
                          <tr key={f.field}>
                            <td>{FIELD_LABELS[f.field] ?? f.field}</td>
                            <td className="num">
                              {f.corrected} / {f.total}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            </Card>
          ))}
          <p className="muted small">
            {t("Pour comparer deux modèles sur les mêmes documents, utilisez le jeu de test « golden » (voir golden/README.md).")}
          </p>
        </div>
      )}
    </>
  );
}
