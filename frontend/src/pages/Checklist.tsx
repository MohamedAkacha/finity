import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { useToast } from "../components/toast";
import { Alert, Avatar, Card, EmptyState, Modal, PageHeader, Spinner } from "../components/ui";
import { errorMessage, useApi } from "../hooks";
import { getLang, t, translate } from "../i18n";
import { mailtoLink, periodLabel, reminderMessage, shiftPeriod, whatsappLink } from "../workflow";

interface Item {
  code: string;
  label: string;
  count: number;
  ok: boolean;
}

interface Row {
  client: { id: string; name: string; contact_email: string | null; contact_phone: string | null };
  items: Item[];
  documents: number;
  missing: string[];
}

interface Data {
  period: string;
  catalog: Record<string, string>;
  clients: Row[];
  complete: number;
  total: number;
}

const thisMonth = () => new Date().toISOString().slice(0, 7);

export default function Checklist({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const period = params.get("period") ?? thisMonth();
  const { data, error, loading, reload } = useApi<Data>(`/workflow/checklist?period=${period}`, [period]);
  const [remind, setRemind] = useState<Row | null>(null);
  const [configure, setConfigure] = useState<Row | null>(null);
  const canEdit = user.role !== "staff";
  const pct = data && data.total ? Math.round((data.complete / data.total) * 100) : 0;
  const codes = data ? Object.keys(data.catalog) : [];
  const used = codes.filter((c) => data?.clients.some((r) => r.items.some((i) => i.code === c)));

  return (
    <>
      <PageHeader
        title={t("Suivi des pièces")}
        subtitle={t("Ce que chaque client a déjà envoyé ce mois-ci, et ce qui manque encore.")}
        actions={
          <div className="row">
            <button className="btn" onClick={() => setParams({ period: shiftPeriod(period, -1) })} aria-label={t("Précédent")}>
              <Icon name="chevronLeft" size={16} />
            </button>
            <input type="month" value={period} onChange={(e) => e.target.value && setParams({ period: e.target.value })} />
            <button className="btn" onClick={() => setParams({ period: shiftPeriod(period, 1) })} aria-label={t("Suivant")}>
              <Icon name="chevronRight" size={16} />
            </button>
          </div>
        }
      />

      {error && <Alert kind="error">{error}</Alert>}

      {data && (
        <div className="recon-hero">
          <div className="ring" style={{ background: `conic-gradient(var(--green) ${pct}%, var(--line) 0)` }}>
            <span>{pct}%</span>
          </div>
          <div style={{ flex: 1, minWidth: 220 }}>
            <h2>{t("{a} clients sur {b} ont tout envoyé", { a: data.complete, b: data.total })}</h2>
            <p className="muted" style={{ margin: "6px 0 0" }}>
              {periodLabel(period, getLang())} · {t("Relancez les autres en un clic par WhatsApp ou e-mail.")}
            </p>
          </div>
        </div>
      )}

      <Card padded={false} className="mt">
        {loading && !data ? (
          <div className="empty">
            <Spinner size={22} />
          </div>
        ) : !data || data.clients.length === 0 ? (
          <EmptyState icon="clients" title={t("Aucun client pour le moment")} />
        ) : (
          <div className="table-wrap">
            <table className="checklist">
              <thead>
                <tr>
                  <th>{t("Client")}</th>
                  {used.map((c) => (
                    <th key={c} className="center">
                      {t(data.catalog[c])}
                    </th>
                  ))}
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.clients.map((r) => (
                  <tr key={r.client.id}>
                    <td>
                      <Link to={`/clients/${r.client.id}`} className="cell-main">
                        <Avatar name={r.client.name} size={30} />
                        <div>
                          <div className="title">{r.client.name}</div>
                          <div className="sub">{t("{n} document(s)", { n: r.documents })}</div>
                        </div>
                      </Link>
                    </td>
                    {used.map((c) => {
                      const it = r.items.find((i) => i.code === c);
                      if (!it) return <td key={c} className="center muted">—</td>;
                      return (
                        <td key={c} className="center">
                          <span className={`check-pill ${it.ok ? "ok" : "missing"}`}>
                            <Icon name={it.ok ? "check" : "clock"} size={13} />
                            {it.ok ? it.count : t("manquant")}
                          </span>
                        </td>
                      );
                    })}
                    <td className="num">
                      <div className="row" style={{ justifyContent: "flex-end", flexWrap: "nowrap" }}>
                        {r.missing.length > 0 ? (
                          <button className="btn sm primary" onClick={() => setRemind(r)}>
                            <Icon name="mail" size={14} /> {t("Relancer")}
                          </button>
                        ) : (
                          <span className="tag green">
                            <Icon name="check" size={12} /> {t("Complet")}
                          </span>
                        )}
                        {canEdit && (
                          <button className="icon-btn" title={t("Pièces attendues")} onClick={() => setConfigure(r)}>
                            <Icon name="settings" size={16} />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <ReminderModal row={remind} period={period} office={user.office.name} catalog={data?.catalog ?? {}} onClose={() => setRemind(null)} />
      <ConfigureModal row={configure} catalog={data?.catalog ?? {}} onClose={() => setConfigure(null)} onSaved={() => void reload()} />
    </>
  );
}

function ReminderModal({
  row,
  period,
  office,
  catalog,
  onClose,
}: {
  row: Row | null;
  period: string;
  office: string;
  catalog: Record<string, string>;
  onClose: () => void;
}) {
  const toast = useToast();
  const [lang, setLang] = useState(getLang());
  const [edited, setEdited] = useState<string | null>(null);
  if (!row) return null;
  const labels = row.missing.map((c) => translate(lang, catalog[c]));
  const text = edited ?? reminderMessage(lang, office, row.client.name, period, labels);
  const subject = lang === "ar" ? `وثائق ${periodLabel(period, lang)}` : `Pièces comptables — ${periodLabel(period, lang)}`;
  const close = () => {
    setEdited(null);
    onClose();
  };

  return (
    <Modal open title={t("Relancer {name}", { name: row.client.name })} onClose={close}>
      <div className="stack">
        <div className="row">
          <span className="muted small">{t("Langue du message")}</span>
          <div className="seg">
            <button type="button" className={lang === "fr" ? "on" : ""} onClick={() => { setLang("fr"); setEdited(null); }}>
              Français
            </button>
            <button type="button" className={lang === "ar" ? "on" : ""} onClick={() => { setLang("ar"); setEdited(null); }}>
              العربية
            </button>
          </div>
        </div>
        <textarea rows={9} dir={lang === "ar" ? "rtl" : "ltr"} value={text} onChange={(e) => setEdited(e.target.value)} />
        <div className="row">
          <button
            className="btn"
            onClick={() => {
              void navigator.clipboard?.writeText(text);
              toast.success(t("Message copié"));
            }}
          >
            <Icon name="documents" size={16} /> {t("Copier")}
          </button>
          <a className="btn success" target="_blank" rel="noreferrer" href={whatsappLink(row.client.contact_phone, text)}>
            <Icon name="mail" size={16} /> WhatsApp
          </a>
          <a className="btn" href={mailtoLink(row.client.contact_email, subject, text)}>
            <Icon name="mail" size={16} /> {t("E-mail")}
          </a>
        </div>
        {!row.client.contact_phone && !row.client.contact_email && (
          <p className="muted small" style={{ margin: 0 }}>
            {t("Astuce : ajoutez le téléphone et l'e-mail du client (bouton ⚙) pour l'envoyer directement.")}
          </p>
        )}
      </div>
    </Modal>
  );
}

function ConfigureModal({
  row,
  catalog,
  onClose,
  onSaved,
}: {
  row: Row | null;
  catalog: Record<string, string>;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const [form, setForm] = useState<{ expected: string[]; email: string; phone: string } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!row) return null;
  const f = form ?? {
    expected: row.items.map((i) => i.code),
    email: row.client.contact_email ?? "",
    phone: row.client.contact_phone ?? "",
  };
  const close = () => {
    setForm(null);
    onClose();
  };
  async function save() {
    setBusy(true);
    try {
      await api.patch(`/clients/${row!.client.id}`, {
        expected_docs: f.expected,
        contact_email: f.email || null,
        contact_phone: f.phone || null,
      });
      toast.success(t("Fiche client enregistrée"));
      onSaved();
      close();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open
      title={t("Pièces attendues chaque mois — {name}", { name: row.client.name })}
      onClose={close}
      footer={
        <>
          <button className="btn ghost" onClick={close}>
            {t("Annuler")}
          </button>
          <button className="btn primary" disabled={busy || f.expected.length === 0} onClick={() => void save()}>
            <Icon name="check" size={16} /> {t("Enregistrer")}
          </button>
        </>
      }
    >
      <div className="stack">
        <div className="stack" style={{ gap: 8 }}>
          {Object.entries(catalog).map(([code, label]) => (
            <label key={code} className="check">
              <input
                type="checkbox"
                checked={f.expected.includes(code)}
                onChange={(e) =>
                  setForm({ ...f, expected: e.target.checked ? [...f.expected, code] : f.expected.filter((c) => c !== code) })
                }
              />
              {t(label)}
            </label>
          ))}
        </div>
        <div className="form-grid">
          <label className="field-label">
            {t("Téléphone (WhatsApp)")}
            <input value={f.phone} placeholder="20 123 456" onChange={(e) => setForm({ ...f, phone: e.target.value })} />
          </label>
          <label className="field-label">
            {t("E-mail du client")}
            <input type="email" value={f.email} onChange={(e) => setForm({ ...f, email: e.target.value })} />
          </label>
        </div>
      </div>
    </Modal>
  );
}
