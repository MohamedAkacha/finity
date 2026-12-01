import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { useToast } from "../components/toast";
import { Alert, Card, EmptyState, PageHeader, Spinner, Tabs } from "../components/ui";
import { formatDate, formatTND } from "../format";
import { errorMessage, useApi } from "../hooks";
import { getLang, t } from "../i18n";
import { obligationTitle, periodLabel, shiftPeriod } from "../workflow";
import { ClientRow } from "./Clients";

type Status = "todo" | "prepared" | "filed";
interface Item {
  client: { id: string; name: string; legal_form: "pm" | "pp" };
  code: string;
  label: string;
  period: string;
  due: string;
  status: Status;
  days_left: number;
  late: boolean;
}
interface Calendar {
  today: string;
  items: Item[];
  clients_without_form: { id: string; name: string }[];
}
type Num = string | number;
interface Figures {
  vat_collected: { rate: string; base: Num; vat: Num }[];
  vat_collected_total: Num;
  vat_deductible: Num;
  credit_reported: Num;
  vat_due: Num;
  credit_to_carry: Num;
  fodec: Num;
  stamp_duty: { invoices: number; amount: Num };
  withholding: { rate: string; gross: Num; withheld: Num }[];
  withholding_total: Num;
  total_to_pay: Num;
  documents: { id: string; filename: string; doc_type: string; journal: string | null }[];
}
interface Monthly {
  client: { id: string; name: string; tax_id: string | null };
  period: string;
  figures: Figures;
  status: Status;
  note: string | null;
  filed_at: string | null;
  documents_pending_review: boolean;
}

const STATUS: Record<Status, { label: string; cls: string }> = {
  todo: { label: t("À faire"), cls: "amber" },
  prepared: { label: t("Préparée"), cls: "indigo" },
  filed: { label: t("Déposée"), cls: "green" },
};

const lastMonth = () => shiftPeriod(new Date().toISOString().slice(0, 7), -1);

export default function Tax({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as "calendar" | "monthly") ?? "calendar";
  return (
    <>
      <PageHeader
        title={t("Fiscalité")}
        subtitle={t("Les échéances de vos clients et la préparation de leurs déclarations mensuelles.")}
      />
      <Alert kind="warning">
        {t("FINITY prépare les montants à partir des pièces approuvées : vérifiez-les avant de déposer sur la plateforme de la DGI. Les dates suivent le calendrier fiscal publié ; un jour férié religieux s'ajoute dans Paramètres.")}
      </Alert>
      <Card padded={false} className="mt no-print">
        <Tabs<"calendar" | "monthly">
          value={tab}
          onChange={(v) => setParams({ tab: v })}
          items={[
            { value: "calendar", label: t("Calendrier") },
            { value: "monthly", label: t("Déclaration mensuelle") },
          ]}
        />
      </Card>
      {tab === "calendar" ? <CalendarView user={user} /> : <MonthlyView user={user} />}
    </>
  );
}

function CalendarView({ user }: { user: User }) {
  const [months, setMonths] = useState(3);
  const { data, loading, reload } = useApi<Calendar>(`/tax/calendar?months=${months}`, [months]);
  const toast = useToast();
  const canEdit = user.role !== "staff";

  async function setStatus(i: Item, status: Status) {
    try {
      await api.put(`/tax/${i.client.id}/filings/${i.code}/${i.period}`, { status });
      toast.success(t("Échéance mise à jour"));
      await reload();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  if (loading && !data)
    return (
      <div className="empty">
        <Spinner size={22} />
      </div>
    );
  if (!data) return null;
  const late = data.items.filter((i) => i.late).length;
  const soon = data.items.filter((i) => !i.late && i.status !== "filed" && i.days_left <= 7).length;

  return (
    <>
      <div className="grid-auto mt">
        <div className="stat-card">
          <div className="stat-label">{t("En retard")}</div>
          <div className="stat-value" style={{ color: late ? "var(--red)" : undefined }}>{late}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">{t("Dans les 7 jours")}</div>
          <div className="stat-value" style={{ color: soon ? "var(--amber)" : undefined }}>{soon}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">{t("Déposées")}</div>
          <div className="stat-value">{data.items.filter((i) => i.status === "filed").length}</div>
        </div>
      </div>

      {data.clients_without_form.length > 0 && (
        <Alert kind="info">
          {t("Forme juridique inconnue (personne morale ou physique) pour :")}{" "}
          {data.clients_without_form.map((c, k) => (
            <span key={c.id}>
              {k > 0 && ", "}
              <Link to={`/clients/${c.id}`}>{c.name}</Link>
            </span>
          ))}
        </Alert>
      )}

      <Card padded={false} className="mt">
        <div className="toolbar">
          <div className="spacer" />
          <select value={months} onChange={(e) => setMonths(Number(e.target.value))}>
            <option value={1}>{t("Ce mois-ci")}</option>
            <option value={3}>{t("3 prochains mois")}</option>
            <option value={12}>{t("12 prochains mois")}</option>
          </select>
        </div>
        {data.items.length === 0 ? (
          <EmptyState icon="calendar" title={t("Aucune échéance")} />
        ) : (
          <div className="deadline-list">
            {data.items.map((i) => (
              <div key={`${i.client.id}-${i.code}-${i.period}`} className={`deadline ${i.late ? "late" : ""} ${i.status}`}>
                <div className="deadline-date">
                  <strong>{new Date(i.due).getUTCDate()}</strong>
                  <span>{periodLabel(i.due.slice(0, 7), getLang()).split(" ")[0]}</span>
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className="title">{obligationTitle(i.label, i.period)}</div>
                  <div className="muted small">
                    <bdi>{i.client.name}</bdi> · {i.client.legal_form === "pm" ? t("Personne morale") : t("Personne physique")}
                    {" · "}
                    {i.status === "filed"
                      ? t("Déposée")
                      : i.late
                        ? t("En retard de {n} jour(s)", { n: -i.days_left })
                        : i.days_left === 0
                          ? t("Aujourd'hui")
                          : t("Dans {n} jour(s)", { n: i.days_left })}
                  </div>
                </div>
                {i.code === "monthly" && (
                  <Link className="btn sm" to={`/tax?tab=monthly&client_id=${i.client.id}&period=${i.period}`}>
                    <Icon name="receipt" size={14} /> {t("Préparer")}
                  </Link>
                )}
                {canEdit ? (
                  <select className={`status-select ${i.status}`} value={i.status} onChange={(e) => void setStatus(i, e.target.value as Status)}>
                    {(Object.keys(STATUS) as Status[]).map((s) => (
                      <option key={s} value={s}>
                        {STATUS[s].label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className={`tag ${STATUS[i.status].cls}`}>{STATUS[i.status].label}</span>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>
    </>
  );
}

function MonthlyView({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const clients = useApi<ClientRow[]>("/clients");
  const clientId = params.get("client_id") ?? "";
  const period = params.get("period") ?? lastMonth();
  const { data, loading, reload } = useApi<Monthly>(clientId ? `/tax/${clientId}/monthly?period=${period}` : null, [clientId, period]);
  const [credit, setCredit] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const canEdit = user.role !== "staff";

  useEffect(() => {
    if (!clientId && clients.data?.length) setParams({ tab: "monthly", client_id: clients.data[0].id, period });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, clients.data]);
  useEffect(() => {
    if (data) setCredit(String(Number(data.figures.credit_reported) || ""));
  }, [data]);

  const set = (k: string, v: string) => setParams({ tab: "monthly", client_id: clientId, period, [k]: v });

  async function save(status: Status) {
    if (!data) return;
    setBusy(true);
    try {
      const creditValue = Number(credit.replace(",", ".")) || 0;
      await api.put(`/tax/${clientId}/filings/monthly/${period}`, {
        status,
        credit_reported: creditValue,
        figures: { ...data.figures, documents: undefined },
      });
      toast.success(status === "filed" ? t("Déclaration marquée déposée") : t("Déclaration enregistrée"));
      await reload();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const f = data?.figures;
  const row = (label: string, value: Num, strong = false) => (
    <tr className={strong ? "subtotal-row" : ""}>
      <td>{label}</td>
      <td className="num">{formatTND(value)}</td>
    </tr>
  );

  return (
    <>
      <Card className="mt no-print">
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
            {t("Mois déclaré")}
            <input type="month" value={period} onChange={(e) => e.target.value && set("period", e.target.value)} />
          </label>
          <label className="field-label">
            {t("Crédit de TVA du mois précédent")}
            <input inputMode="decimal" value={credit} disabled={!canEdit} placeholder="0,000" onChange={(e) => setCredit(e.target.value)} />
          </label>
        </div>
      </Card>

      {loading && !data ? (
        <div className="empty">
          <Spinner size={22} />
        </div>
      ) : !data || !f ? null : (
        <>
          {data.documents_pending_review && (
            <Alert kind="warning">{t("Des pièces de ce mois attendent encore la révision : elles ne sont pas comptées.")}</Alert>
          )}
          <div className="print-only print-head">
            <h2>{t("Préparation de la déclaration mensuelle")}</h2>
            <p>
              {data.client.name} · {data.client.tax_id ?? ""} · {periodLabel(period, getLang())}
            </p>
          </div>
          <div className="grid-2 mt">
            <Card title={t("TVA")} icon="percent" padded={false}>
              <table className="report">
                <tbody>
                  {f.vat_collected.map((v) => (
                    <tr key={v.rate}>
                      <td>{t("TVA collectée {rate} % (base {base})", { rate: v.rate, base: formatTND(v.base) })}</td>
                      <td className="num">{formatTND(v.vat)}</td>
                    </tr>
                  ))}
                  {row(t("Total TVA collectée"), f.vat_collected_total, true)}
                  {row(t("TVA déductible"), f.vat_deductible)}
                  {row(t("Crédit reporté du mois précédent"), f.credit_reported)}
                  {Number(f.vat_due) > 0
                    ? row(t("TVA à payer"), f.vat_due, true)
                    : row(t("Crédit de TVA à reporter"), f.credit_to_carry, true)}
                </tbody>
              </table>
            </Card>
            <Card title={t("Autres montants")} icon="receipt" padded={false}>
              <table className="report">
                <tbody>
                  {f.withholding.map((w) => (
                    <tr key={w.rate}>
                      <td>{t("Retenues à la source opérées {rate} % (brut {gross})", { rate: w.rate, gross: formatTND(w.gross) })}</td>
                      <td className="num">{formatTND(w.withheld)}</td>
                    </tr>
                  ))}
                  {row(t("Total retenues à la source"), f.withholding_total)}
                  {row(t("FODEC collecté"), f.fodec)}
                  {row(t("Droit de timbre ({n} factures)", { n: f.stamp_duty.invoices }), f.stamp_duty.amount)}
                  {row(t("Total à payer (estimation)"), f.total_to_pay, true)}
                </tbody>
              </table>
            </Card>
          </div>

          <Card title={t("Pièces prises en compte")} icon="documents" className="mt" padded={false}>
            {f.documents.length === 0 ? (
              <EmptyState icon="documents" title={t("Aucune pièce approuvée sur ce mois")} />
            ) : (
              <table>
                <tbody>
                  {f.documents.map((d) => (
                    <tr key={d.id}>
                      <td>
                        <Link to={`/documents/${d.id}`}>{d.filename}</Link>
                      </td>
                      <td className="muted">{d.journal === "VTE" ? t("Vente") : d.doc_type === "withholding" ? t("Retenue") : t("Achat")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>

          <div className="row mt no-print">
            <span className={`tag ${STATUS[data.status].cls}`}>{STATUS[data.status].label}</span>
            {data.filed_at && <span className="muted small">{t("Déposée le {date}", { date: formatDate(data.filed_at) })}</span>}
            <div className="spacer" />
            <button className="btn" onClick={() => window.print()}>
              <Icon name="file" size={16} /> {t("Imprimer / PDF")}
            </button>
            {canEdit && (
              <>
                <button className="btn" disabled={busy} onClick={() => void save("prepared")}>
                  <Icon name="check" size={16} /> {t("Enregistrer comme préparée")}
                </button>
                <button className="btn success" disabled={busy} onClick={() => void save("filed")}>
                  <Icon name="check" size={16} /> {t("Marquer déposée")}
                </button>
              </>
            )}
          </div>
        </>
      )}
    </>
  );
}
