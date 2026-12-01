import { useState } from "react";
import { Icon } from "../components/Icon";
import { Alert, Card, EmptyState, PageHeader, StatCard } from "../components/ui";
import { formatDate } from "../format";
import { useApi } from "../hooks";
import { t, tm } from "../i18n";
import { AI_MODE_LABELS, AI_MODES } from "../workflow";

interface Lot {
  bucket: "plan" | "pack" | "other";
  remaining: number;
  granted: number;
  expires_at: string | null;
}
interface Balance {
  status: "trial" | "active" | "expired";
  balance: number;
  plan_credits: number;
  low: boolean;
  lots: Lot[];
  subscription: {
    plan: string;
    label: string;
    billing: "monthly" | "annual";
    paid_until: string;
    monthly_credits: number;
    max_clients: number | null;
    max_users: number | null;
    period_start: string;
    period_end: string;
    days_left: number;
    without: string[];
    price_month: number;
    discount_percent: number | null;
    discount_until: string | null;
  } | null;
  pricing: Record<string, number>;
  mode_multipliers: Record<string, number>;
  purchase_instructions: string | null;
}
interface Plans {
  plans: {
    code: string;
    label: string;
    price_month: number;
    price_year: number;
    credits: number;
    max_clients: number | null;
    max_users: number | null;
    without?: string[];
  }[];
  packs: { code: string; credits: number; price: number }[];
  pack_validity_months: number;
  annual_free_months: number;
}
interface Ledger {
  total: number;
  items: { id: string; kind: string; amount: number; reference: string | null; note: string | null; created_at: string; expires_at: string | null }[];
}

const KIND: Record<string, { label: string; cls: string }> = {
  grant: { label: t("Abonnement"), cls: "green" },
  purchase: { label: t("Achat"), cls: "green" },
  reserve: { label: t("Réservation"), cls: "" },
  release: { label: t("Libération"), cls: "" },
  consume: { label: t("Consommation"), cls: "indigo" },
  adjust: { label: t("Ajustement"), cls: "amber" },
  expire: { label: t("Expiration"), cls: "red" },
};
const BUCKET: Record<string, string> = { plan: t("Crédits de l'abonnement"), pack: t("Recharge"), other: t("Crédits offerts / sans expiration") };
const PRICING: Record<string, { label: string; icon: string }> = {
  structured: { label: t("XML El Fatoora / relevé CSV-Excel"), icon: "code" },
  digital_pdf: { label: t("PDF numérique (par page)"), icon: "file" },
  ocr: { label: t("Facture ou certificat scanné (par page)"), icon: "image" },
  ocr_bank: { label: t("Extrait bancaire scanné (par page)"), icon: "bank" },
};
const STATUS: Record<string, { label: string; cls: string }> = {
  trial: { label: t("Essai"), cls: "amber" },
  active: { label: t("Actif"), cls: "green" },
  expired: { label: t("Expiré"), cls: "red" },
};
const dt = (n: number) => t("{n} DT HT", { n: n.toLocaleString("fr-FR") });
const limit = (n: number | null) => (n === null ? t("illimité") : String(n));

export default function Credits() {
  const balance = useApi<Balance>("/credits/balance");
  const plans = useApi<Plans>("/credits/plans");
  const stats = useApi<{ credits_used_month: number }>("/stats/overview");
  const [page, setPage] = useState(1);
  const ledger = useApi<Ledger>(`/credits/ledger?page=${page}`);
  const b = balance.data;
  const sub = b?.subscription;
  const used = stats.data?.credits_used_month ?? 0;

  return (
    <>
      <PageHeader
        title={t("Abonnement & crédits")}
        subtitle={t("Votre formule, les crédits disponibles et leur date d'expiration. Un échec technique est remboursé automatiquement.")}
      />

      {b?.status === "expired" && (
        <Alert kind="error">{t("Abonnement expiré le {date} : vos données restent consultables et exportables. Renouvelez pour importer et traiter de nouvelles pièces.", { date: formatDate(sub?.paid_until ?? "") })}</Alert>
      )}
      {b?.status === "active" && sub && sub.days_left <= 7 && (
        <Alert kind="warning">{t("Votre abonnement se termine dans {n} jour(s) ({date}).", { n: sub.days_left, date: formatDate(sub.paid_until) })}</Alert>
      )}
      {sub?.discount_percent && sub.discount_until && (
        <Alert kind="success">{t("Offre de lancement : −{p} % jusqu'au {date}.", { p: sub.discount_percent, date: formatDate(sub.discount_until) })}</Alert>
      )}
      {b?.low && b.status !== "expired" && <Alert kind="warning">{t("Il reste moins de 20 % de vos crédits du mois : pensez à une recharge.")}</Alert>}

      <div className="grid-auto">
        <StatCard
          label={t("Formule")}
          value={sub ? sub.label : t("Essai")}
          icon="credits"
          tone="violet"
          hint={
            b
              ? STATUS[b.status].label +
                (sub ? ` · ${sub.billing === "annual" ? t("annuel") : t("mensuel")} · ${dt(sub.price_month)}` : "")
              : undefined
          }
        />
        <StatCard label={t("Crédits disponibles")} value={b?.balance ?? "—"} icon="zap" tone={b?.low ? "red" : "indigo"} hint={t("abonnement + recharges")} />
        <StatCard label={t("Utilisés ce mois")} value={used} icon="chart" tone="slate" />
        <StatCard
          label={t("Payé jusqu'au")}
          value={sub ? formatDate(sub.paid_until) : "—"}
          icon="calendar"
          tone="slate"
          hint={sub ? t("Période de crédits : {a} → {b}", { a: formatDate(sub.period_start), b: formatDate(sub.period_end) }) : t("Pas encore d'abonnement")}
        />
      </div>

      <div className="grid-2 mt">
        <Card title={t("Vos crédits")} icon="credits">
          {!b?.lots.length ? (
            <EmptyState icon="credits" title={t("Aucun crédit disponible")} />
          ) : (
            b.lots.map((l, k) => (
              <div key={k} className="lot-row">
                <span>
                  <strong>{BUCKET[l.bucket]}</strong>
                  <span className="muted small" style={{ display: "block" }}>
                    {l.expires_at ? t("Expire le {date}", { date: formatDate(l.expires_at) }) : t("Sans date d'expiration")}
                  </span>
                </span>
                <bdi dir="ltr" className="num" style={{ fontWeight: 700 }}>
                  {l.remaining} / {l.granted}
                </bdi>
              </div>
            ))
          )}
          <p className="muted small" style={{ marginBottom: 0 }}>
            {t("Les crédits de l'abonnement sont utilisés en premier et ne sont pas reportés au mois suivant. Les recharges restent valables {n} mois.", {
              n: plans.data?.pack_validity_months ?? 12,
            })}
          </p>
        </Card>
        <Card title={t("Consommation par page")} icon="receipt" padded={false}>
          <table>
            <tbody>
              {b &&
                Object.entries(b.pricing).map(([k, v]) => (
                  <tr key={k}>
                    <td>
                      <div className="cell-main">
                        <div className="file-icon">
                          <Icon name={PRICING[k]?.icon ?? "file"} size={16} />
                        </div>
                        <span>{PRICING[k]?.label ?? k}</span>
                      </div>
                    </td>
                    <td className="num">
                      <strong>{v}</strong> {t("crédit(s)")}
                    </td>
                  </tr>
                ))}
              {b &&
                AI_MODES.filter((m) => m !== "auto").map((m) => (
                  <tr key={m}>
                    <td className="muted">{t("Mode {mode}", { mode: AI_MODE_LABELS[m] })}</td>
                    <td className="num">× {b.mode_multipliers[m]}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </Card>
      </div>

      {plans.data && (
        <Card title={t("Formules")} icon="rocket" className="mt">
          <div className="plan-grid">
            {plans.data.plans.map((p) => (
              <div key={p.code} className={`plan-card ${sub?.plan === p.code ? "current" : ""}`}>
                <div className="row">
                  <strong>{p.label}</strong>
                  {sub?.plan === p.code && <span className="tag indigo">{t("Votre formule")}</span>}
                </div>
                <div className="price">{dt(p.price_month)}</div>
                <div className="muted small">{t("par mois · ou {y} par an ({n} mois offerts)", { y: dt(p.price_year), n: plans.data!.annual_free_months })}</div>
                <ul>
                  <li>{t("{n} crédits par mois", { n: p.credits })}</li>
                  <li>{t("Clients : {n}", { n: limit(p.max_clients) })}</li>
                  <li>{t("Utilisateurs : {n}", { n: limit(p.max_users) })}</li>
                  {p.without?.length ? (
                    <li className="muted">{t("Sans Fiscalité ni Honoraires")}</li>
                  ) : (
                    <li>{t("Fiscalité, tâches et honoraires inclus")}</li>
                  )}
                </ul>
              </div>
            ))}
          </div>
          <h3 style={{ margin: "18px 0 8px" }}>{t("Recharges de crédits")}</h3>
          <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
            {plans.data.packs.map((p) => (
              <span key={p.code} className="tag" style={{ padding: "6px 12px", fontSize: 13 }}>
                {t("{n} crédits", { n: p.credits })} — {dt(p.price)}
              </span>
            ))}
          </div>
          <p className="muted small" style={{ marginBottom: 0 }}>
            {b?.purchase_instructions ??
              t("Pour souscrire, renouveler ou recharger : contactez FINITY. Paiement par virement ; l'abonnement ou les crédits sont activés dès réception, avec facture. Prix hors TVA.")}
          </p>
        </Card>
      )}

      <Card title={t("Historique des mouvements")} icon="clock" padded={false} className="mt">
        {ledger.data && ledger.data.items.length === 0 ? (
          <EmptyState icon="credits" title={t("Aucun mouvement")} />
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t("Date")}</th>
                <th>{t("Opération")}</th>
                <th className="num">{t("Crédits")}</th>
                <th>{t("Note")}</th>
              </tr>
            </thead>
            <tbody>
              {ledger.data?.items.map((r) => (
                <tr key={r.id}>
                  <td className="muted">{formatDate(r.created_at)}</td>
                  <td>
                    <span className={`tag ${KIND[r.kind]?.cls ?? ""}`}>{KIND[r.kind]?.label ?? r.kind}</span>
                  </td>
                  <td className="num" style={{ fontWeight: 600, color: r.amount < 0 ? "var(--red)" : "var(--green)" }}>
                    {r.amount > 0 ? `+${r.amount}` : r.amount}
                  </td>
                  <td>
                    {r.note ? tm(r.note) : <span className="muted">—</span>}
                    {r.expires_at && r.amount > 0 && <span className="muted small"> · {t("expire le {date}", { date: formatDate(r.expires_at) })}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {ledger.data && ledger.data.total > 50 && (
          <div className="table-foot">
            <span>{t("{n} mouvements", { n: ledger.data.total })}</span>
            <div className="spacer" />
            <button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              <Icon name="chevronLeft" size={14} /> {t("Précédent")}
            </button>
            <button className="btn sm" disabled={page * 50 >= ledger.data.total} onClick={() => setPage(page + 1)}>
              {t("Suivant")} <Icon name="chevronRight" size={14} />
            </button>
          </div>
        )}
      </Card>
    </>
  );
}
