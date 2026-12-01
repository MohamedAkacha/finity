import { ChangeEvent, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Avatar, Card, EmptyState, PageHeader, Tabs } from "../components/ui";
import { useToast } from "../components/toast";
import { errorMessage, useApi } from "../hooks";
import { ClientRow } from "./Clients";
import { t } from "../i18n";
import { AI_MODE_LABELS, AI_MODES, AiMode, modeWarning } from "../workflow";

interface Partner {
  id: string;
  kind: string;
  name: string;
  tax_id: string;
  default_account: string | null;
}

type Tab = "info" | "partners" | "accounts";

export default function ClientDetail({ user }: { user: User }) {
  const { id } = useParams();
  const { data: client, error, setData } = useApi<ClientRow>(`/clients/${id}`);
  const accounts = useApi<{ number: string; label: string }[]>(`/clients/${id}/accounts`);
  const partners = useApi<Partner[]>(`/clients/${id}/partners`);
  const people = useApi<{ items: { id: string; name: string }[] }>("/tasks/people");
  const [form, setForm] = useState<ClientRow | null>(null);
  const [tab, setTab] = useState<Tab>("info");
  const [accountFilter, setAccountFilter] = useState("");
  const toast = useToast();
  const canEdit = user.role !== "staff";

  useEffect(() => setForm(client), [client]);
  if (error) return <Alert kind="error">{error}</Alert>;
  if (!client || !form) return <p className="muted">{t("Chargement…")}</p>;

  async function save() {
    try {
      const updated = await api.patch<ClientRow>(`/clients/${id}`, {
        name: form!.name,
        tax_id: form!.tax_id,
        tax_regime: form!.tax_regime,
        activity: form!.activity,
        contact_phone: form!.contact_phone || null,
        contact_email: form!.contact_email || null,
        legal_form: form!.legal_form || null,
        teledeclaration: !!form!.teledeclaration,
        owner_id: form!.owner_id || null,
        ai_mode: form!.ai_mode || null,
        archived: form!.archived,
      });
      setData(updated);
      toast.success(t("Fiche client enregistrée"));
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function importAccounts(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await api.post<{ imported: number }>(`/clients/${id}/accounts/import`, fd);
      toast.success(t("{n} comptes importés", { n: r.imported }));
      void accounts.reload();
    } catch (err) {
      toast.error(errorMessage(err));
    }
    e.target.value = "";
  }

  async function setPartnerAccount(p: Partner, value: string) {
    try {
      await api.patch(`/clients/${id}/partners/${p.id}`, { default_account: value || null });
      toast.success(t("Compte par défaut de {name} : {account}", { name: p.name, account: value || t("aucun") }));
      void partners.reload();
    } catch (err) {
      toast.error(errorMessage(err));
    }
  }

  const filteredAccounts = (accounts.data ?? []).filter(
    (a) => !accountFilter || a.number.startsWith(accountFilter) || a.label.toLowerCase().includes(accountFilter.toLowerCase()),
  );

  return (
    <>
      <PageHeader
        back={{ to: "/clients", label: t("Clients") }}
        title={
          <span className="row" style={{ gap: 12 }}>
            <Avatar name={client.name} size={40} /> {client.name}
            {client.archived && <span className="tag">{t("Archivé")}</span>}
          </span>
        }
        subtitle={client.tax_id ? <span className="mono">{client.tax_id}</span> : t("Matricule fiscal non renseigné")}
        actions={
          <>
            <Link to={`/documents?client_id=${id}`} className="btn">
              <Icon name="documents" size={16} /> {t("Documents")}
            </Link>
            <Link to={`/reconciliation?client_id=${id}`} className="btn">
              <Icon name="link" size={16} /> {t("Rapprochement")}
            </Link>
            <Link to={`/upload?client_id=${id}`} className="btn primary">
              <Icon name="upload" size={16} /> {t("Importer des pièces")}
            </Link>
          </>
        }
      />
      {!client.tax_id && (
        <Alert kind="warning">
          {t("Sans matricule fiscal, FINITY ne peut pas savoir si une facture est un achat ou une vente. Renseignez-le ci-dessous.")}
        </Alert>
      )}

      <Card padded={false}>
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { value: "info", label: t("Informations") },
            { value: "partners", label: t("Fournisseurs & clients"), count: partners.data?.length },
            { value: "accounts", label: t("Plan comptable"), count: accounts.data?.length },
          ]}
        />

        {tab === "info" && (
          <div style={{ padding: 18 }}>
            <div className="form-grid">
              {(
                [
                  ["name", t("Raison sociale")],
                  ["tax_id", t("Matricule fiscal")],
                  ["tax_regime", t("Régime fiscal")],
                  ["activity", t("Activité")],
                  ["contact_phone", t("Téléphone (WhatsApp)")],
                  ["contact_email", t("E-mail du client")],
                ] as const
              ).map(([k, label]) => (
                <label key={k} className="field-label">
                  {label}
                  <input
                    className={k === "tax_id" ? "mono" : ""}
                    disabled={!canEdit}
                    value={form[k] ?? ""}
                    onChange={(e) => setForm({ ...form, [k]: e.target.value })}
                  />
                </label>
              ))}
            </div>
            <div className="form-grid" style={{ marginTop: 14 }}>
                <label className="field-label">
                  {t("Forme juridique (calendrier fiscal)")}
                  <select
                    disabled={!canEdit}
                    value={form.legal_form ?? ""}
                    onChange={(e) => setForm({ ...form, legal_form: (e.target.value || null) as ClientRow["legal_form"] })}
                  >
                    <option value="">
                      {form.legal_form_guess
                        ? t("Selon le matricule : {form}", { form: form.legal_form_guess === "pm" ? t("Personne morale") : t("Personne physique") })
                        : t("— Non renseignée —")}
                    </option>
                    <option value="pm">{t("Personne morale")}</option>
                    <option value="pp">{t("Personne physique")}</option>
                  </select>
                </label>
                <label className="field-label">
                  {t("Responsable du dossier")}
                  <span className="hint">{t("Reçoit les tâches automatiques de ce client")}</span>
                  <select disabled={!canEdit} value={form.owner_id ?? ""} onChange={(e) => setForm({ ...form, owner_id: e.target.value || null })}>
                    <option value="">{t("— Non attribuée —")}</option>
                    {people.data?.items.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field-label">
                  {t("Intelligence artificielle")}
                  <span className="hint">{t("Pour les clients aux documents difficiles (scans de mauvaise qualité…)")}</span>
                  <select disabled={!canEdit} value={form.ai_mode ?? ""} onChange={(e) => setForm({ ...form, ai_mode: (e.target.value || null) as AiMode | null })}>
                    <option value="">{t("Réglage du cabinet")}</option>
                    {AI_MODES.map((m) => (
                      <option key={m} value={m}>
                        {AI_MODE_LABELS[m]}
                      </option>
                    ))}
                  </select>
                  {form.ai_mode && modeWarning(form.ai_mode, { auto: 1, precise: 3, maximum: 6 }) && (
                    <span className="hint" style={{ color: "var(--amber)" }}>
                      {modeWarning(form.ai_mode, { auto: 1, precise: 3, maximum: 6 })}
                    </span>
                  )}
                </label>
              </div>
              <label className="check" style={{ marginTop: 12, marginInlineEnd: 18 }}>
                <input
                  type="checkbox"
                  disabled={!canEdit}
                  checked={!!form.teledeclaration}
                  onChange={(e) => setForm({ ...form, teledeclaration: e.target.checked })}
                />
                {t("Adhère à la télédéclaration (échéance mensuelle plus tôt)")}
              </label>
            {canEdit && (
              <div className="row" style={{ marginTop: 18 }}>
                <label className="check">
                  <input type="checkbox" checked={form.archived} onChange={(e) => setForm({ ...form, archived: e.target.checked })} />
                  {t("Client archivé (masqué des listes)")}
                </label>
                <div className="spacer" />
                <button className="btn primary" onClick={save}>
                  <Icon name="check" size={16} /> {t("Enregistrer")}
                </button>
              </div>
            )}
          </div>
        )}

        {tab === "partners" &&
          (partners.data?.length ? (
            <>
              <div style={{ padding: "14px 18px 0" }}>
                <Alert kind="info">
                  {t("Le compte choisi ici est proposé automatiquement pour les prochaines factures de ce partenaire. FINITY l'apprend aussi à chaque approbation.")}
                </Alert>
              </div>
              <table>
                <thead>
                  <tr>
                    <th>{t("Partenaire")}</th>
                    <th>{t("Type")}</th>
                    <th>{t("Matricule")}</th>
                    <th>{t("Compte par défaut")}</th>
                  </tr>
                </thead>
                <tbody>
                  {partners.data.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <div className="cell-main">
                          <Avatar name={p.name} size={28} />
                          <span className="title">{p.name}</span>
                        </div>
                      </td>
                      <td>
                        <span className={`tag ${p.kind === "supplier" ? "indigo" : "green"}`}>
                          {p.kind === "supplier" ? t("Fournisseur") : t("Client")}
                        </span>
                      </td>
                      <td className="mono">{p.tax_id}</td>
                      <td>
                        <input
                          className="mono"
                          disabled={!canEdit}
                          defaultValue={p.default_account ?? ""}
                          placeholder={t("ex. 6061")}
                          onBlur={(e) => {
                            if (e.target.value !== (p.default_account ?? "")) void setPartnerAccount(p, e.target.value);
                          }}
                          style={{ width: 120 }}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : (
            <EmptyState
              icon="users"
              title={t("Aucun partenaire reconnu")}
              text={t("Les fournisseurs et clients apparaissent ici automatiquement après le traitement des factures.")}
            />
          ))}

        {tab === "accounts" && (
          <>
            <div className="toolbar">
              <div className="input-icon" style={{ flex: 1, maxWidth: 320 }}>
                <Icon name="search" size={16} />
                <input
                  placeholder={t("Filtrer par numéro ou libellé")}
                  value={accountFilter}
                  onChange={(e) => setAccountFilter(e.target.value)}
                  style={{ width: "100%" }}
                />
              </div>
              <div className="spacer" />
              {canEdit && (
                <label className="btn">
                  <Icon name="upload" size={16} /> {t("Importer un CSV")}
                  <input type="file" accept=".csv,.txt" hidden onChange={importAccounts} />
                </label>
              )}
            </div>
            {filteredAccounts.length ? (
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 140 }}>{t("Compte")}</th>
                    <th>{t("Libellé")}</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAccounts.slice(0, 400).map((a) => (
                    <tr key={a.number}>
                      <td className="mono">{a.number}</td>
                      <td>{a.label}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <EmptyState
                icon="receipt"
                title={t("Plan comptable vide")}
                text={t("Importez un fichier CSV à deux colonnes : numéro de compte ; libellé.")}
              />
            )}
          </>
        )}
      </Card>
    </>
  );
}
