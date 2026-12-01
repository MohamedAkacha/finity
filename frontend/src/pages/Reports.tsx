import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Icon } from "../components/Icon";
import { Alert, Card, EmptyState, PageHeader, Spinner, Tabs } from "../components/ui";
import { formatDate, formatTND } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { csvAmount, toCsv } from "../workflow";
import { ClientRow } from "./Clients";

type Num = string | number;
interface BalanceRow {
  account: string;
  label: string | null;
  debit: Num;
  credit: Num;
  balance_debit: Num;
  balance_credit: Num;
}
interface BalanceData {
  client: { name: string };
  rows: BalanceRow[];
  totals: { debit: Num; credit: Num; balance_debit: Num; balance_credit: Num };
}
interface LedgerLine {
  date: string;
  journal: string;
  piece: string;
  label: string;
  debit: Num;
  credit: Num;
  balance: Num;
}
interface LedgerAccount {
  account: string;
  label: string | null;
  lines: LedgerLine[];
  debit: Num;
  credit: Num;
  balance: Num;
}
type Tab = "balance" | "ledger";

const year = new Date().getFullYear();

function download(name: string, csv: string) {
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

const signed = (v: Num) => formatTND(Number(v) || 0);

export default function Reports() {
  const [params, setParams] = useSearchParams();
  const clients = useApi<ClientRow[]>("/clients");
  const clientId = params.get("client_id") ?? "";
  const from = params.get("from") ?? `${year}-01-01`;
  const to = params.get("to") ?? `${year}-12-31`;
  const tab = (params.get("tab") as Tab) ?? "balance";
  const [pending, setPending] = useState(false);
  const [account, setAccount] = useState("");
  const q = `date_from=${from}&date_to=${to}&include_pending=${pending}`;
  const bal = useApi<BalanceData>(clientId && tab === "balance" ? `/reports/${clientId}/balance?${q}` : null, [q, clientId, tab]);
  const led = useApi<{ client: { name: string }; accounts: LedgerAccount[] }>(
    clientId && tab === "ledger" ? `/reports/${clientId}/ledger?${q}${account ? `&account=${encodeURIComponent(account)}` : ""}` : null,
    [q, clientId, tab, account],
  );

  useEffect(() => {
    if (!clientId && clients.data?.length) set("client_id", clients.data[0].id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, clients.data]);

  function set(key: string, value: string) {
    const p = new URLSearchParams(params);
    if (value) p.set(key, value);
    else p.delete(key);
    setParams(p);
  }

  const clientName = clients.data?.find((c) => c.id === clientId)?.name ?? "";

  function exportCsv() {
    if (tab === "balance" && bal.data) {
      const rows: (string | number)[][] = [[t("Compte"), t("Libellé"), t("Débit"), t("Crédit"), t("Solde débiteur"), t("Solde créditeur")]];
      bal.data.rows.forEach((r) =>
        rows.push([r.account, r.label ?? "", csvAmount(r.debit), csvAmount(r.credit), csvAmount(r.balance_debit), csvAmount(r.balance_credit)]),
      );
      download(`balance_${clientName}_${from}_${to}.csv`, toCsv(rows));
    }
    if (tab === "ledger" && led.data) {
      const rows: (string | number)[][] = [[t("Compte"), t("Date"), t("Journal"), t("N° pièce"), t("Libellé"), t("Débit"), t("Crédit"), t("Solde")]];
      led.data.accounts.forEach((a) =>
        a.lines.forEach((l) =>
          rows.push([a.account, l.date, l.journal, l.piece, l.label, csvAmount(l.debit), csvAmount(l.credit), csvAmount(l.balance)]),
        ),
      );
      download(`grand-livre_${clientName}_${from}_${to}.csv`, toCsv(rows));
    }
  }

  const loading = (tab === "balance" ? bal.loading && !bal.data : led.loading && !led.data) && !!clientId;
  const error = tab === "balance" ? bal.error : led.error;

  return (
    <>
      <PageHeader
        title={t("Rapports")}
        subtitle={t("Balance et grand livre du client, à partir des écritures approuvées.")}
        actions={
          <div className="row no-print">
            <button className="btn" onClick={exportCsv} disabled={!clientId}>
              <Icon name="sheet" size={16} /> {t("Exporter CSV")}
            </button>
            <button className="btn" onClick={() => window.print()} disabled={!clientId}>
              <Icon name="file" size={16} /> {t("Imprimer / PDF")}
            </button>
          </div>
        }
      />

      <Card className="no-print">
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
            {t("Du")}
            <input type="date" value={from} onChange={(e) => set("from", e.target.value)} />
          </label>
          <label className="field-label">
            {t("Au")}
            <input type="date" value={to} onChange={(e) => set("to", e.target.value)} />
          </label>
          {tab === "ledger" && (
            <label className="field-label">
              {t("Compte (ou début du numéro)")}
              <input value={account} placeholder={t("ex. 401")} onChange={(e) => setAccount(e.target.value.trim())} />
            </label>
          )}
        </div>
        <label className="check" style={{ marginTop: 12 }}>
          <input type="checkbox" checked={pending} onChange={(e) => setPending(e.target.checked)} />
          {t("Inclure les pièces encore à réviser (provisoire)")}
        </label>
      </Card>

      <div className="print-only print-head">
        <h2>{tab === "balance" ? t("Balance générale") : t("Grand livre")}</h2>
        <p>
          {clientName} · {formatDate(from)} → {formatDate(to)}
          {pending ? ` · ${t("provisoire")}` : ""}
        </p>
      </div>

      <Card padded={false} className="mt">
        <div className="no-print">
          <Tabs<Tab>
            value={tab}
            onChange={(v) => set("tab", v)}
            items={[
              { value: "balance", label: t("Balance générale") },
              { value: "ledger", label: t("Grand livre") },
            ]}
          />
        </div>
        {error && <Alert kind="error">{error}</Alert>}
        {loading ? (
          <div className="empty">
            <Spinner size={22} />
          </div>
        ) : tab === "balance" ? (
          !bal.data || bal.data.rows.length === 0 ? (
            <EmptyState icon="sheet" title={t("Aucune écriture sur cette période")} text={t("Approuvez des pièces de ce client pour voir sa balance.")} />
          ) : (
            <table className="report">
              <thead>
                <tr>
                  <th>{t("Compte")}</th>
                  <th>{t("Libellé")}</th>
                  <th className="num">{t("Débit")}</th>
                  <th className="num">{t("Crédit")}</th>
                  <th className="num">{t("Solde débiteur")}</th>
                  <th className="num">{t("Solde créditeur")}</th>
                </tr>
              </thead>
              <tbody>
                {bal.data.rows.map((r) => (
                  <tr key={r.account}>
                    <td className="mono">{r.account}</td>
                    <td>{r.label ?? <span className="muted">—</span>}</td>
                    <td className="num">{Number(r.debit) ? formatTND(r.debit) : ""}</td>
                    <td className="num">{Number(r.credit) ? formatTND(r.credit) : ""}</td>
                    <td className="num">{Number(r.balance_debit) ? formatTND(r.balance_debit) : ""}</td>
                    <td className="num">{Number(r.balance_credit) ? formatTND(r.balance_credit) : ""}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td colSpan={2}>{t("Totaux")}</td>
                  <td className="num">{formatTND(bal.data.totals.debit)}</td>
                  <td className="num">{formatTND(bal.data.totals.credit)}</td>
                  <td className="num">{formatTND(bal.data.totals.balance_debit)}</td>
                  <td className="num">{formatTND(bal.data.totals.balance_credit)}</td>
                </tr>
              </tfoot>
            </table>
          )
        ) : !led.data || led.data.accounts.length === 0 ? (
          <EmptyState icon="sheet" title={t("Aucune écriture sur cette période")} />
        ) : (
          <table className="report">
            <thead>
              <tr>
                <th>{t("Date")}</th>
                <th>{t("Journal")}</th>
                <th>{t("N° pièce")}</th>
                <th>{t("Libellé")}</th>
                <th className="num">{t("Débit")}</th>
                <th className="num">{t("Crédit")}</th>
                <th className="num">{t("Solde")}</th>
              </tr>
            </thead>
            {led.data.accounts.map((a) => (
              <tbody key={a.account}>
                <tr className="group-row">
                  <td colSpan={7}>
                    <span className="mono">{a.account}</span> {a.label ?? ""}
                  </td>
                </tr>
                {a.lines.map((l, i) => (
                  <tr key={i}>
                    <td>{formatDate(l.date)}</td>
                    <td>{l.journal}</td>
                    <td className="mono">{l.piece}</td>
                    <td>{l.label}</td>
                    <td className="num">{Number(l.debit) ? formatTND(l.debit) : ""}</td>
                    <td className="num">{Number(l.credit) ? formatTND(l.credit) : ""}</td>
                    <td className="num">{signed(l.balance)}</td>
                  </tr>
                ))}
                <tr className="subtotal-row">
                  <td colSpan={4}>{t("Total {account}", { account: a.account })}</td>
                  <td className="num">{formatTND(a.debit)}</td>
                  <td className="num">{formatTND(a.credit)}</td>
                  <td className="num">{signed(a.balance)}</td>
                </tr>
              </tbody>
            ))}
          </table>
        )}
      </Card>
    </>
  );
}
