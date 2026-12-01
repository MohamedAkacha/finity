import { FormEvent, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { useToast } from "../components/toast";
import { Alert, Card, ConfirmModal, EmptyState, Modal, PageHeader, Spinner, Tabs } from "../components/ui";
import { formatDate, formatTND, parseAmount } from "../format";
import { errorMessage, useApi } from "../hooks";
import { getLang, t } from "../i18n";
import { invoiceTotals, periodLabel } from "../workflow";
import { ClientRow } from "./Clients";

type Num = string | number;
type InvStatus = "paid" | "partial" | "overdue" | "unpaid" | "cancelled";
interface Invoice {
  id: string;
  number: string;
  client: { id: string; name: string | null };
  period: string | null;
  issue_date: string;
  due_date: string;
  lines: { label: string; amount: Num }[];
  amount_ht: Num;
  vat_rate: Num;
  vat: Num;
  stamp: Num;
  total: Num;
  paid: Num;
  withheld: Num;
  remaining: Num;
  note: string | null;
  status: InvStatus;
}
interface FullInvoice extends Invoice {
  client_details: { name: string; tax_id: string | null; email: string | null; phone: string | null };
  office: { name: string; tax_id: string | null; address: string; phone: string; rib: string; footer: string };
  payments: { id: string; paid_on: string; amount: Num; withheld: Num; method: string; reference: string | null }[];
}
interface SummaryRow {
  client: { id: string; name: string };
  monthly_fee: Num | null;
  invoice: { id: string; number: string; status: InvStatus } | null;
  invoiced: Num;
  received: Num;
  due: Num;
  overdue: Num;
}
interface Summary {
  period: string;
  clients: SummaryRow[];
  totals: { invoiced: Num; received: Num; due: Num; overdue: Num; monthly_fees: Num };
  to_invoice: number;
}
interface FeeSettings {
  vat_rate: string;
  stamp: string;
  payment_days: number;
  prefix: string;
  address: string;
  phone: string;
  rib: string;
  footer: string;
}
type Tab = "follow" | "invoices" | "settings";

const STATUS: Record<InvStatus, { label: string; cls: string }> = {
  paid: { label: t("Payée"), cls: "green" },
  partial: { label: t("Partiellement payée"), cls: "indigo" },
  overdue: { label: t("En retard"), cls: "red" },
  unpaid: { label: t("Non payée"), cls: "amber" },
  cancelled: { label: t("Annulée"), cls: "" },
};
const METHODS: Record<string, string> = {
  transfer: t("Virement"),
  cheque: t("Chèque"),
  cash: t("Espèces"),
  other: t("Autre"),
};
const thisMonth = () => new Date().toISOString().slice(0, 7);
const StatusTag = ({ s }: { s: InvStatus }) => <span className={`tag ${STATUS[s].cls}`}>{STATUS[s].label}</span>;

export default function Fees() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) ?? "follow";
  const invoiceId = params.get("invoice");
  return (
    <>
      <div className="no-print">
        <PageHeader
          title={t("Honoraires")}
          subtitle={t("Les honoraires mensuels de vos clients, les factures et les encaissements. Visible par l'administrateur seulement.")}
        />
      </div>
      {invoiceId ? (
        <InvoiceView id={invoiceId} onBack={() => setParams({ tab: "invoices" })} />
      ) : (
        <>
          <Card padded={false} className="no-print">
            <Tabs<Tab>
              value={tab}
              onChange={(v) => setParams({ tab: v })}
              items={[
                { value: "follow", label: t("Suivi du mois") },
                { value: "invoices", label: t("Factures") },
                { value: "settings", label: t("Paramètres de facturation") },
              ]}
            />
          </Card>
          {tab === "follow" && <FollowView open={(id) => setParams({ invoice: id })} />}
          {tab === "invoices" && <InvoicesView open={(id) => setParams({ invoice: id })} />}
          {tab === "settings" && <SettingsView />}
        </>
      )}
    </>
  );
}

function FollowView({ open }: { open: (id: string) => void }) {
  const [period, setPeriod] = useState(thisMonth());
  const { data, loading, reload } = useApi<Summary>(`/fees/summary?period=${period}`, [period]);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function saveFee(row: SummaryRow, value: string) {
    const amount = value.trim() ? parseAmount(value) : null;
    if (value.trim() && amount === null) return toast.error(t("Montant invalide"));
    if (Number(row.monthly_fee ?? 0) === Number(amount ?? 0)) return;
    try {
      await api.put(`/fees/clients/${row.client.id}`, { monthly_fee: amount });
      toast.success(t("Honoraires enregistrés"));
      await reload();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function generate() {
    setBusy(true);
    try {
      const r = await api.post<{ created: number }>("/fees/generate", { period });
      toast.success(t("{n} facture(s) créée(s)", { n: r.created }));
      await reload();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="row mt">
        <label className="field-label" style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
          {t("Mois")}
          <input type="month" value={period} onChange={(e) => e.target.value && setPeriod(e.target.value)} />
        </label>
        <div className="spacer" />
        <button className="btn primary" disabled={busy || !data?.to_invoice} onClick={() => void generate()}>
          <Icon name="receipt" size={16} /> {t("Générer les factures de {period} ({n})", { period: periodLabel(period, getLang()), n: data?.to_invoice ?? 0 })}
        </button>
      </div>
      {loading && !data ? (
        <div className="empty">
          <Spinner size={22} />
        </div>
      ) : !data ? null : (
        <>
          <div className="grid-auto mt">
            <div className="stat-card">
              <div className="stat-label">{t("Honoraires mensuels (HT)")}</div>
              <div className="stat-value num">{formatTND(data.totals.monthly_fees)}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">{t("Encaissé (toutes factures)")}</div>
              <div className="stat-value num">{formatTND(data.totals.received)}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">{t("Reste à encaisser")}</div>
              <div className="stat-value num">{formatTND(data.totals.due)}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">{t("Dont en retard")}</div>
              <div className="stat-value num" style={{ color: Number(data.totals.overdue) ? "var(--red)" : undefined }}>
                {formatTND(data.totals.overdue)}
              </div>
            </div>
          </div>
          <Card padded={false} className="mt">
            {data.clients.length === 0 ? (
              <EmptyState icon="clients" title={t("Aucun client")} />
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>{t("Client")}</th>
                    <th>{t("Honoraires mensuels (HT)")}</th>
                    <th>{t("Facture du mois")}</th>
                    <th className="num">{t("Facturé")}</th>
                    <th className="num">{t("Encaissé")}</th>
                    <th className="num">{t("Reste dû")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.clients.map((r) => (
                    <tr key={r.client.id}>
                      <td>
                        <bdi>{r.client.name}</bdi>
                      </td>
                      <td>
                        <input
                          className="fee-input"
                          inputMode="decimal"
                          placeholder="0,000"
                          defaultValue={r.monthly_fee ? String(Number(r.monthly_fee)) : ""}
                          key={`${r.client.id}-${r.monthly_fee}`}
                          onBlur={(e) => void saveFee(r, e.target.value)}
                          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                        />
                      </td>
                      <td>
                        {r.invoice ? (
                          <button className="link-btn" onClick={() => open(r.invoice!.id)}>
                            <span className="mono">{r.invoice.number}</span> <StatusTag s={r.invoice.status} />
                          </button>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td className="num">{formatTND(r.invoiced)}</td>
                      <td className="num">{formatTND(r.received)}</td>
                      <td className="num" style={{ color: Number(r.overdue) ? "var(--red)" : undefined }}>
                        {formatTND(r.due)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </>
      )}
    </>
  );
}

function InvoicesView({ open }: { open: (id: string) => void }) {
  const [filter, setFilter] = useState("");
  const { data, loading, reload } = useApi<{ items: Invoice[] }>(`/fees/invoices${filter ? `?status=${filter}` : ""}`, [filter]);
  const [creating, setCreating] = useState(false);

  return (
    <Card padded={false} className="mt">
      <div className="toolbar">
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">{t("Toutes les factures")}</option>
          <option value="open">{t("Non soldées")}</option>
          <option value="overdue">{t("En retard")}</option>
          <option value="paid">{t("Payées")}</option>
          <option value="cancelled">{t("Annulées")}</option>
        </select>
        <div className="spacer" />
        <button className="btn primary" onClick={() => setCreating(true)}>
          <Icon name="plus" size={16} /> {t("Nouvelle facture")}
        </button>
      </div>
      {loading && !data ? (
        <div className="empty">
          <Spinner size={22} />
        </div>
      ) : !data?.items.length ? (
        <EmptyState icon="receipt" title={t("Aucune facture")} text={t("Fixez les honoraires mensuels dans « Suivi du mois », puis générez les factures.")} />
      ) : (
        <table>
          <thead>
            <tr>
              <th>{t("N°")}</th>
              <th>{t("Client")}</th>
              <th>{t("Date")}</th>
              <th>{t("Échéance")}</th>
              <th className="num">{t("Total TTC")}</th>
              <th className="num">{t("Reste dû")}</th>
              <th>{t("Statut")}</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={i.id} className="clickable" onClick={() => open(i.id)}>
                <td className="mono">{i.number}</td>
                <td>
                  <bdi>{i.client.name}</bdi>
                </td>
                <td>{formatDate(i.issue_date)}</td>
                <td>{formatDate(i.due_date)}</td>
                <td className="num">{formatTND(i.total)}</td>
                <td className="num">{formatTND(i.remaining)}</td>
                <td>
                  <StatusTag s={i.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <NewInvoice
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(id) => {
          setCreating(false);
          void reload();
          open(id);
        }}
      />
    </Card>
  );
}

function NewInvoice({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: string) => void }) {
  const clients = useApi<ClientRow[]>(open ? "/clients" : null, [open]);
  const settings = useApi<FeeSettings>(open ? "/fees/settings" : null, [open]);
  const [clientId, setClientId] = useState("");
  const [lines, setLines] = useState([{ label: "", amount: "" }]);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const totals = invoiceTotals(lines.map((l) => l.amount), settings.data?.vat_rate ?? 19, settings.data?.stamp ?? 1);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const parsed = lines.filter((l) => l.label.trim()).map((l) => ({ label: l.label.trim(), amount: parseAmount(l.amount) }));
    if (!clientId || !parsed.length || parsed.some((l) => l.amount === null)) return toast.error(t("Client, libellé et montant obligatoires"));
    setBusy(true);
    try {
      const inv = await api.post<Invoice>("/fees/invoices", { client_id: clientId, lines: parsed });
      setLines([{ label: "", amount: "" }]);
      onCreated(inv.id);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} title={t("Nouvelle facture d'honoraires")} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <label className="field-label">
          {t("Client")}
          <select required value={clientId} onChange={(e) => setClientId(e.target.value)}>
            <option value="">{t("— Choisir —")}</option>
            {clients.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        {lines.map((l, k) => (
          <div className="row" key={k}>
            <input
              style={{ flex: 3 }}
              placeholder={t("Libellé (ex. Bilan annuel 2025)")}
              value={l.label}
              onChange={(e) => setLines(lines.map((x, j) => (j === k ? { ...x, label: e.target.value } : x)))}
            />
            <input
              style={{ flex: 1 }}
              inputMode="decimal"
              placeholder={t("Montant HT")}
              value={l.amount}
              onChange={(e) => setLines(lines.map((x, j) => (j === k ? { ...x, amount: e.target.value } : x)))}
            />
            {lines.length > 1 && (
              <button type="button" className="icon-btn" aria-label={t("Supprimer")} onClick={() => setLines(lines.filter((_, j) => j !== k))}>
                <Icon name="x" size={14} />
              </button>
            )}
          </div>
        ))}
        <button type="button" className="btn sm ghost" style={{ alignSelf: "flex-start" }} onClick={() => setLines([...lines, { label: "", amount: "" }])}>
          <Icon name="plus" size={14} /> {t("Ajouter une ligne")}
        </button>
        <div className="muted small">
          {t("HT {ht} · TVA {vat} · Timbre {stamp} · Total TTC {total}", {
            ht: formatTND(totals.ht),
            vat: formatTND(totals.vat),
            stamp: formatTND(totals.stamp),
            total: formatTND(totals.total),
          })}
        </div>
        <div className="modal-foot inline">
          <button type="button" className="btn ghost" onClick={onClose}>
            {t("Annuler")}
          </button>
          <button className="btn primary" disabled={busy}>
            {t("Créer la facture")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function InvoiceView({ id, onBack }: { id: string; onBack: () => void }) {
  const { data, loading, reload } = useApi<FullInvoice>(`/fees/invoices/${id}`, [id]);
  const [pay, setPay] = useState({ paid_on: new Date().toISOString().slice(0, 10), amount: "", withheld: "", method: "transfer", reference: "" });
  const [cancelling, setCancelling] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  useEffect(() => {
    if (data) setPay((p) => ({ ...p, amount: Number(data.remaining) ? String(Number(data.remaining)) : "" }));
  }, [data]);

  async function addPayment(e: FormEvent) {
    e.preventDefault();
    const amount = pay.amount.trim() ? parseAmount(pay.amount) : 0;
    const withheld = pay.withheld.trim() ? parseAmount(pay.withheld) : 0;
    if (amount === null || withheld === null) return toast.error(t("Montant invalide"));
    setBusy(true);
    try {
      await api.post(`/fees/invoices/${id}/payments`, { ...pay, amount, withheld, reference: pay.reference || null });
      toast.success(t("Règlement enregistré"));
      setPay((p) => ({ ...p, withheld: "", reference: "" }));
      await reload();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function deletePayment(paymentId: string) {
    try {
      await api.del(`/fees/invoices/${id}/payments/${paymentId}`);
      await reload();
    } catch (err) {
      toast.error(errorMessage(err));
    }
  }

  async function cancel() {
    setCancelling(false);
    try {
      await api.post(`/fees/invoices/${id}/cancel`);
      toast.success(t("Facture annulée"));
      await reload();
    } catch (err) {
      toast.error(errorMessage(err));
    }
  }

  if (loading && !data)
    return (
      <div className="empty">
        <Spinner size={22} />
      </div>
    );
  if (!data) return null;
  const o = data.office;
  const c = data.client_details;
  return (
    <>
      <div className="row no-print">
        <button className="btn ghost" onClick={onBack}>
          <Icon name="chevronLeft" size={16} /> {t("Factures")}
        </button>
        <StatusTag s={data.status} />
        <div className="spacer" />
        <button className="btn" onClick={() => window.print()}>
          <Icon name="file" size={16} /> {t("Imprimer / PDF")}
        </button>
        {data.status !== "cancelled" && Number(data.paid) + Number(data.withheld) === 0 && (
          <button className="btn danger" onClick={() => setCancelling(true)}>
            <Icon name="x" size={16} /> {t("Annuler la facture")}
          </button>
        )}
      </div>
      {!o.address && (
        <div className="no-print">
          <Alert kind="info">{t("Ajoutez l'adresse et le RIB du cabinet dans « Paramètres de facturation » : ils apparaîtront sur la facture.")}</Alert>
        </div>
      )}

      <div className="invoice-sheet mt">
        <div className="invoice-head">
          <div>
            <div className="invoice-office">{o.name}</div>
            {o.tax_id && <div>{t("Matricule fiscal : {id}", { id: o.tax_id })}</div>}
            {o.address && <div>{o.address}</div>}
            {o.phone && <div>{t("Tél. {phone}", { phone: o.phone })}</div>}
          </div>
          <div className="invoice-title">
            <h2>{t("FACTURE")}</h2>
            <div className="mono">{data.number}</div>
            {data.status === "cancelled" && <div className="invoice-cancelled">{t("ANNULÉE")}</div>}
          </div>
        </div>
        <div className="invoice-meta">
          <div>
            <div className="muted small">{t("Client")}</div>
            <strong>
              <bdi>{c.name}</bdi>
            </strong>
            {c.tax_id && <div>{t("Matricule fiscal : {id}", { id: c.tax_id })}</div>}
          </div>
          <div>
            <div>{t("Date : {date}", { date: formatDate(data.issue_date) })}</div>
            <div>{t("Échéance : {date}", { date: formatDate(data.due_date) })}</div>
          </div>
        </div>
        <table className="report invoice-lines">
          <thead>
            <tr>
              <th>{t("Désignation")}</th>
              <th className="num">{t("Montant HT")}</th>
            </tr>
          </thead>
          <tbody>
            {data.lines.map((l, k) => (
              <tr key={k}>
                <td>{l.label}</td>
                <td className="num">{formatTND(l.amount)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td>{t("Total HT")}</td>
              <td className="num">{formatTND(data.amount_ht)}</td>
            </tr>
            <tr>
              <td>{t("TVA {rate} %", { rate: Number(data.vat_rate) })}</td>
              <td className="num">{formatTND(data.vat)}</td>
            </tr>
            <tr>
              <td>{t("Droit de timbre")}</td>
              <td className="num">{formatTND(data.stamp)}</td>
            </tr>
            <tr className="invoice-total">
              <td>{t("Total TTC")}</td>
              <td className="num">{formatTND(data.total)}</td>
            </tr>
          </tfoot>
        </table>
        {o.rib && <div className="mt small">{t("Règlement par virement : RIB {rib}", { rib: o.rib })}</div>}
        {o.footer && <div className="muted small mt">{o.footer}</div>}
      </div>

      <div className="grid-2 mt no-print">
        <Card title={t("Règlements")} icon="wallet" padded={false}>
          {data.payments.length === 0 ? (
            <EmptyState icon="wallet" title={t("Aucun règlement")} />
          ) : (
            <table>
              <tbody>
                {data.payments.map((p) => (
                  <tr key={p.id}>
                    <td>{formatDate(p.paid_on)}</td>
                    <td>
                      {METHODS[p.method] ?? p.method}
                      {p.reference && <span className="muted small"> · {p.reference}</span>}
                    </td>
                    <td className="num">
                      {formatTND(p.amount)}
                      {Number(p.withheld) > 0 && <div className="muted small">{t("+ retenue {amount}", { amount: formatTND(p.withheld) })}</div>}
                    </td>
                    <td style={{ width: 40 }}>
                      <button className="icon-btn" aria-label={t("Supprimer")} onClick={() => void deletePayment(p.id)}>
                        <Icon name="trash" size={14} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="toolbar" style={{ borderBottom: 0, borderTop: "1px solid var(--line)" }}>
            <span>{t("Reste dû")}</span>
            <div className="spacer" />
            <strong className="num">{formatTND(data.remaining)}</strong>
          </div>
        </Card>
        {data.status !== "cancelled" && data.status !== "paid" && (
          <Card title={t("Enregistrer un règlement")} icon="plus">
            <form className="stack" onSubmit={addPayment}>
              <div className="form-grid">
                <label className="field-label">
                  {t("Date")}
                  <input type="date" required value={pay.paid_on} onChange={(e) => setPay({ ...pay, paid_on: e.target.value })} />
                </label>
                <label className="field-label">
                  {t("Mode")}
                  <select value={pay.method} onChange={(e) => setPay({ ...pay, method: e.target.value })}>
                    {Object.entries(METHODS).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field-label">
                  {t("Montant reçu")}
                  <input inputMode="decimal" value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} />
                </label>
                <label className="field-label">
                  {t("Retenue à la source")}
                  <span className="hint">{t("Gardée par le client (certificat de retenue)")}</span>
                  <input inputMode="decimal" placeholder="0,000" value={pay.withheld} onChange={(e) => setPay({ ...pay, withheld: e.target.value })} />
                </label>
                <label className="field-label">
                  {t("Référence (n° de chèque…)")}
                  <input maxLength={100} value={pay.reference} onChange={(e) => setPay({ ...pay, reference: e.target.value })} />
                </label>
              </div>
              <button className="btn success" style={{ alignSelf: "flex-start" }} disabled={busy}>
                <Icon name="check" size={16} /> {t("Enregistrer le règlement")}
              </button>
            </form>
          </Card>
        )}
      </div>
      <ConfirmModal
        open={cancelling}
        title={t("Annuler la facture {n} ?", { n: data.number })}
        text={t("Le numéro reste utilisé ; le mois pourra être facturé à nouveau.")}
        danger
        confirmLabel={t("Annuler la facture")}
        onClose={() => setCancelling(false)}
        onConfirm={() => void cancel()}
      />
    </>
  );
}

function SettingsView() {
  const { data, setData } = useApi<FeeSettings>("/fees/settings");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  if (!data)
    return (
      <div className="empty">
        <Spinner size={22} />
      </div>
    );
  const set = (k: keyof FeeSettings, v: string) => setData({ ...data, [k]: k === "payment_days" ? Number(v) || 0 : v });

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const saved = await api.put<FeeSettings>("/fees/settings", {
        ...data,
        vat_rate: parseAmount(String(data!.vat_rate)) ?? 0,
        stamp: parseAmount(String(data!.stamp)) ?? 0,
        prefix: data!.prefix.toUpperCase(),
      });
      setData(saved);
      toast.success(t("Paramètres enregistrés"));
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="mt">
      <form className="stack" onSubmit={save}>
        <Alert kind="warning">{t("Taux à vérifier avec votre expert-comptable et après chaque loi de finances. Ils s'appliquent aux nouvelles factures seulement.")}</Alert>
        <div className="form-grid">
          <label className="field-label">
            {t("TVA sur les honoraires (%)")}
            <input inputMode="decimal" value={data.vat_rate} onChange={(e) => set("vat_rate", e.target.value)} />
          </label>
          <label className="field-label">
            {t("Droit de timbre par facture (DT)")}
            <input inputMode="decimal" value={data.stamp} onChange={(e) => set("stamp", e.target.value)} />
          </label>
          <label className="field-label">
            {t("Délai de paiement (jours)")}
            <input type="number" min={0} max={365} value={data.payment_days} onChange={(e) => set("payment_days", e.target.value)} />
          </label>
          <label className="field-label">
            {t("Préfixe des numéros")}
            <span className="hint">{t("Exemple : {n}", { n: `${data.prefix || "H"}-${new Date().getFullYear()}-0001` })}</span>
            <input maxLength={6} value={data.prefix} onChange={(e) => set("prefix", e.target.value.replace(/[^A-Za-z0-9]/g, ""))} />
          </label>
        </div>
        <div className="form-grid">
          <label className="field-label">
            {t("Adresse du cabinet")}
            <input maxLength={300} value={data.address} onChange={(e) => set("address", e.target.value)} />
          </label>
          <label className="field-label">
            {t("Téléphone")}
            <input maxLength={60} value={data.phone} onChange={(e) => set("phone", e.target.value)} />
          </label>
          <label className="field-label">
            {t("RIB")}
            <input maxLength={60} value={data.rib} onChange={(e) => set("rib", e.target.value)} />
          </label>
        </div>
        <label className="field-label">
          {t("Mention en bas de facture")}
          <input maxLength={300} value={data.footer} onChange={(e) => set("footer", e.target.value)} />
        </label>
        <button className="btn primary" style={{ alignSelf: "flex-start" }} disabled={busy}>
          <Icon name="check" size={16} /> {t("Enregistrer")}
        </button>
      </form>
    </Card>
  );
}

