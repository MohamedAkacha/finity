import { FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Avatar, Card, EmptyState, Modal, PageHeader, SkeletonRows, Tabs } from "../components/ui";
import { useToast } from "../components/toast";
import { errorMessage, useApi } from "../hooks";
import { t } from "../i18n";

export interface ClientRow {
  id: string;
  name: string;
  tax_id: string | null;
  tax_regime: string | null;
  activity: string | null;
  archived: boolean;
  contact_email?: string | null;
  contact_phone?: string | null;
  expected_docs?: string[];
  legal_form?: "pm" | "pp" | null;
  legal_form_guess?: "pm" | "pp" | null;
  teledeclaration?: boolean;
  owner_id?: string | null;
  ai_mode?: "auto" | "precise" | "maximum" | null;
  documents?: number;
}

export default function Clients({ user }: { user: User }) {
  const [q, setQ] = useState("");
  const [tab, setTab] = useState<"active" | "archived">("active");
  const { data, error, loading, reload } = useApi<ClientRow[]>(
    `/clients?archived=${tab === "archived"}${q ? `&q=${encodeURIComponent(q)}` : ""}`,
  );
  const [showForm, setShowForm] = useState(false);
  const navigate = useNavigate();
  const canEdit = user.role !== "staff";

  return (
    <>
      <PageHeader
        title={t("Clients")}
        subtitle={t("Les entreprises dont votre cabinet tient la comptabilité.")}
        actions={
          canEdit && (
            <button className="btn primary" onClick={() => setShowForm(true)}>
              <Icon name="plus" size={16} /> {t("Nouveau client")}
            </button>
          )
        }
      />
      {error && <Alert kind="error">{error}</Alert>}

      <Card padded={false}>
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { value: "active", label: t("Actifs") },
            { value: "archived", label: t("Archivés") },
          ]}
        />
        <div className="toolbar">
          <div className="input-icon" style={{ flex: 1, maxWidth: 360 }}>
            <Icon name="search" size={16} />
            <input
              placeholder={t("Rechercher par nom ou matricule fiscal")}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              style={{ width: "100%" }}
            />
          </div>
          <div className="spacer" />
          <button className="btn ghost sm" onClick={() => void reload()}>
            <Icon name="refresh" size={14} /> {t("Actualiser")}
          </button>
        </div>
        {data && data.length === 0 ? (
          <EmptyState
            icon="clients"
            title={q ? t("Aucun résultat") : tab === "archived" ? t("Aucun client archivé") : t("Aucun client pour le moment")}
            text={q ? t("Essayez un autre nom ou matricule.") : t("Ajoutez votre premier client pour commencer à importer ses pièces.")}
            action={
              canEdit && !q && tab === "active" ? (
                <button className="btn primary" onClick={() => setShowForm(true)}>
                  <Icon name="plus" size={16} /> {t("Nouveau client")}
                </button>
              ) : undefined
            }
          />
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t("Client")}</th>
                <th>{t("Matricule fiscal")}</th>
                <th>{t("Régime")}</th>
                <th className="num">{t("Documents")}</th>
                <th />
              </tr>
            </thead>
            {loading && !data ? (
              <SkeletonRows cols={5} />
            ) : (
              <tbody>
                {data?.map((c) => (
                  <tr key={c.id} className="clickable" onClick={() => navigate(`/clients/${c.id}`)}>
                    <td>
                      <div className="cell-main">
                        <Avatar name={c.name} size={32} />
                        <div>
                          <div className="title">{c.name}</div>
                          {c.activity && <div className="sub">{c.activity}</div>}
                        </div>
                      </div>
                    </td>
                    <td className="mono">
                      {c.tax_id || (
                        <span className="tag amber">
                          <Icon name="alert" size={12} /> {t("manquant")}
                        </span>
                      )}
                    </td>
                    <td>{c.tax_regime || <span className="muted">—</span>}</td>
                    <td className="num">{c.documents}</td>
                    <td className="num">
                      <Icon name="chevronRight" size={16} className="muted" />
                    </td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        )}
      </Card>

      <NewClientModal
        open={showForm}
        onClose={() => setShowForm(false)}
        onCreated={(id) => {
          setShowForm(false);
          navigate(`/clients/${id}`);
        }}
      />
    </>
  );
}

function NewClientModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: string) => void }) {
  const empty = { name: "", tax_id: "", tax_regime: "", activity: "" };
  const [form, setForm] = useState(empty);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const c = await api.post<ClientRow>("/clients", form);
      toast.success(t("Client « {name} » créé", { name: c.name }));
      setForm(empty);
      onCreated(c.id);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} title={t("Nouveau client")} onClose={onClose}>
      <form className="stack" onSubmit={submit} autoComplete="off">
        <label className="field-label">
          {t("Raison sociale")}
          <input required autoFocus value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </label>
        <label className="field-label">
          {t("Matricule fiscal")}
          <input
            className="mono"
            value={form.tax_id}
            placeholder="1234567A/M/000"
            onChange={(e) => setForm({ ...form, tax_id: e.target.value })}
          />
          <span className="hint">{t("Indispensable pour distinguer automatiquement achats et ventes.")}</span>
        </label>
        <div className="grid-2" style={{ gap: 12 }}>
          <label className="field-label">
            {t("Régime fiscal")}
            <input value={form.tax_regime} placeholder={t("Réel, forfaitaire…")} onChange={(e) => setForm({ ...form, tax_regime: e.target.value })} />
          </label>
          <label className="field-label">
            {t("Activité")}
            <input value={form.activity} placeholder={t("Commerce, services…")} onChange={(e) => setForm({ ...form, activity: e.target.value })} />
          </label>
        </div>
        {error && <Alert kind="error">{error}</Alert>}
        <div className="modal-foot inline">
          <button type="button" className="btn ghost" onClick={onClose}>
            {t("Annuler")}
          </button>
          <button className="btn primary" disabled={busy}>
            <Icon name="check" size={16} /> {t("Créer le client")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
