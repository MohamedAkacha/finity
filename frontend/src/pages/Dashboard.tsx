import { Link, useNavigate } from "react-router-dom";
import { User } from "../api";
import { greeting, percent } from "../charts";
import { BarChart, Donut } from "../components/Charts";
import { Icon, fileIcon } from "../components/Icon";
import { Alert, Card, ConfidenceBadge, EmptyState, StatCard, StatusBadge } from "../components/ui";
import { formatDate } from "../format";
import { useApi } from "../hooks";
import { locale, t } from "../i18n";
import { GettingStarted } from "../components/GettingStarted";
import { SafeApproval } from "../components/SafeApproval";

interface Overview {
  today: number;
  by_status: Record<string, number>;
  to_review_with_errors: number;
  duplicates: number;
  credits_balance: number;
  credits_used_month: number;
  month: { imported: number; approved: number; avg_confidence: number | null };
  to_review_by_client: { client_id: string; name: string; count: number }[];
  per_day: { day: string; count: number }[];
  by_type: { doc_type: string; label: string; count: number }[];
  recent: {
    id: string;
    filename: string;
    client_name: string;
    status: string;
    doc_type_label: string | null;
    confidence: number | null;
    created_at: string;
  }[];
}

const TYPE_COLORS = ["#6366f1", "#22c55e", "#f59e0b", "#06b6d4", "#ec4899", "#94a3b8"];
const MINUTES_SAVED_PER_DOC = 4; // rough manual-entry time per document, shown as an estimate

export default function Dashboard({ user }: { user: User }) {
  const { data, error } = useApi<Overview>("/stats/overview");
  const navigate = useNavigate();
  const firstName = user.full_name.split(" ")[0];

  if (error) return <Alert kind="error">{error}</Alert>;
  if (!data) {
    return (
      <div className="grid-auto">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="stat-card">
            <span className="skeleton" style={{ width: "100%", height: 50 }} />
          </div>
        ))}
      </div>
    );
  }

  const s = data.by_status;
  const toReview = s.to_review ?? 0;
  const pending = (s.uploaded ?? 0) + (s.processing ?? 0);
  const total = Object.values(s).reduce((a, b) => a + b, 0);
  const hoursSaved = Math.round((data.month.approved * MINUTES_SAVED_PER_DOC) / 6) / 10;
  const days = data.per_day.map((d) => {
    const dt = new Date(d.day);
    return {
      label: dt.toLocaleDateString(locale(), { day: "2-digit" }),
      title: dt.toLocaleDateString(locale(), { weekday: "long", day: "numeric", month: "long" }),
      value: d.count,
    };
  });

  return (
    <>
      <GettingStarted />
      <SafeApproval canApprove={user.role !== "staff"} />
      <div className="hero">
        <div style={{ flex: 1, minWidth: 260 }}>
          <h2>
            {t("{greeting}, {name}", { greeting: t(greeting(new Date().getHours())), name: firstName })} 👋
          </h2>
          <p>
            {toReview > 0
              ? (data.to_review_with_errors ? t("{n} document(s) attendent votre révision, dont {e} avec des erreurs à corriger.", { n: toReview, e: data.to_review_with_errors }) : t("{n} document(s) attendent votre révision.", { n: toReview }))
              : pending > 0
                ? t("{n} document(s) en cours de traitement.", { n: pending })
                : t("Tout est à jour. Importez les pièces de vos clients pour commencer.")}
          </p>
        </div>
        {toReview > 0 && (
          <Link to="/documents?status=to_review" className="btn white">
            <Icon name="eye" size={16} /> {t("Commencer la révision")}
          </Link>
        )}
        <Link to="/upload" className="btn">
          <Icon name="upload" size={16} /> {t("Importer")}
        </Link>
      </div>

      <div className="grid-auto">
        <StatCard
          label={t("À réviser")}
          value={toReview}
          icon="eye"
          tone="amber"
          to="/documents?status=to_review"
          hint={data.to_review_with_errors ? t("{n} avec erreurs", { n: data.to_review_with_errors }) : t("Aucune erreur bloquante")}
        />
        <StatCard
          label={t("Importés ce mois")}
          value={data.month.imported}
          icon="documents"
          tone="indigo"
          to="/documents"
          hint={t("{today} aujourd'hui · {n} en traitement", { today: data.today, n: pending })}
        />
        <StatCard
          label={t("Approuvés ce mois")}
          value={data.month.approved}
          icon="check"
          tone="green"
          hint={hoursSaved > 0 ? t("≈ {h} h de saisie évitées (estimation)", { h: hoursSaved }) : t("Temps de saisie évité : —")}
        />
        <StatCard
          label={t("Crédits restants")}
          value={data.credits_balance}
          icon="credits"
          tone={data.credits_balance < 20 ? "red" : "violet"}
          to={user.role === "admin" ? "/credits" : undefined}
          hint={t("{n} utilisés ce mois", { n: data.credits_used_month })}
        />
      </div>

      {(data.duplicates > 0 || (s.failed ?? 0) > 0) && (
        <div className="row" style={{ marginTop: 16 }}>
          {data.duplicates > 0 && (
            <Link to="/documents?status=to_review" className="tag amber">
              <Icon name="alert" size={13} /> {t("{n} doublon(s) détecté(s)", { n: data.duplicates })}
            </Link>
          )}
          {(s.failed ?? 0) > 0 && (
            <Link to="/documents?status=failed" className="tag red">
              <Icon name="x" size={13} /> {t("{n} échec(s) de traitement", { n: s.failed ?? 0 })}
            </Link>
          )}
        </div>
      )}

      <div className="grid-3" style={{ marginTop: 16 }}>
        <Card title={t("Documents importés — 14 derniers jours")} icon="dashboard">
          <BarChart data={days} />
        </Card>
        <Card title={t("Par type de document")} icon="layers">
          {data.by_type.length ? (
            <Donut
              centerLabel={t("documents")}
              items={data.by_type.map((ty, i) => ({ label: t(ty.label), value: ty.count, color: TYPE_COLORS[i % TYPE_COLORS.length] }))}
            />
          ) : (
            <EmptyState icon="documents" title={t("Pas encore de données")} />
          )}
        </Card>
      </div>

      <div className="grid-3" style={{ marginTop: 16 }}>
        <Card
          title={t("Derniers documents")}
          icon="clock"
          padded={false}
          actions={
            <Link to="/documents" className="btn ghost sm">
              {t("Tout voir")} <Icon name="arrowRight" size={14} />
            </Link>
          }
        >
          {data.recent.length === 0 ? (
            <EmptyState
              title={t("Aucun document")}
              text={t("Importez des factures, avoirs, certificats de retenue ou relevés bancaires.")}
              action={
                <Link to="/upload" className="btn primary">
                  <Icon name="upload" size={16} /> {t("Importer")}
                </Link>
              }
            />
          ) : (
            <table>
              <tbody>
                {data.recent.map((d) => (
                  <tr key={d.id} className="clickable" onClick={() => navigate(`/documents/${d.id}`)}>
                    <td>
                      <div className="cell-main">
                        <div className="file-icon">
                          <Icon name={fileIcon(d.filename)} size={16} />
                        </div>
                        <div style={{ minWidth: 0 }}>
                          <div className="title">{d.filename}</div>
                          <div className="sub">
                            {d.client_name} · {d.doc_type_label ? t(d.doc_type_label) : t("Type en cours")} · {formatDate(d.created_at)}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td>
                      <ConfidenceBadge value={d.confidence} />
                    </td>
                    <td className="num">
                      <StatusBadge status={d.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <div className="stack">
          <Card title={t("À réviser par client")} icon="clients">
            {data.to_review_by_client.length === 0 ? (
              <p className="muted" style={{ margin: 0 }}>
                {t("Rien en attente.")}
              </p>
            ) : (
              data.to_review_by_client.map((c) => (
                <Link key={c.client_id} to={`/documents?status=to_review&client_id=${c.client_id}`} className="list-row">
                  <span style={{ flex: 1, color: "var(--text)", fontWeight: 500 }}>{c.name}</span>
                  <span className="tag amber">{c.count}</span>
                  <Icon name="chevronRight" size={14} />
                </Link>
              ))
            )}
          </Card>
          <Card title={t("Qualité ce mois")} icon="sparkles">
            <div className="list-row">
              <span style={{ flex: 1 }} className="muted">
                {t("Confiance moyenne")}
              </span>
              <ConfidenceBadge value={data.month.avg_confidence} />
            </div>
            <div className="list-row">
              <span style={{ flex: 1 }} className="muted">
                {t("Taux d'approbation")}
              </span>
              <strong>{percent(data.month.approved, data.month.imported)}%</strong>
            </div>
            <div className="progress" style={{ marginTop: 6 }}>
              <span style={{ width: `${percent(data.month.approved, data.month.imported)}%` }} />
            </div>
            <div className="list-row" style={{ marginTop: 6 }}>
              <span style={{ flex: 1 }} className="muted">
                {t("Total documents")}
              </span>
              <strong>{total}</strong>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
