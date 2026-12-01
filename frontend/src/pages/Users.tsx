import { FormEvent, useState } from "react";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Avatar, Card, Modal, PageHeader, PromptModal } from "../components/ui";
import { useToast } from "../components/toast";
import { errorMessage, useApi } from "../hooks";
import { ROLE_LABELS } from "../format";
import { t } from "../i18n";

interface UserRow {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  totp_enabled?: boolean;
}

const ROLE_HELP: Record<string, string> = {
  staff: t("Importe les pièces et corrige les données."),
  accountant: t("Approuve les écritures et exporte vers le logiciel comptable."),
  admin: t("Tout, y compris utilisateurs, crédits et paramètres."),
};

export default function Users({ user }: { user: User }) {
  const { data, reload } = useApi<UserRow[]>("/users");
  const [showNew, setShowNew] = useState(false);
  const [pwdFor, setPwdFor] = useState<UserRow | null>(null);
  const toast = useToast();

  async function update(u: UserRow, patch: Partial<UserRow> & { password?: string }, message: string) {
    try {
      await api.patch(`/users/${u.id}`, patch);
      toast.success(message);
      void reload();
    } catch (err) {
      toast.error(errorMessage(err));
    }
  }

  async function reset2fa(u: UserRow) {
    try {
      await api.post(`/users/${u.id}/reset-2fa`);
      toast.success(t("Double authentification retirée pour {name}", { name: u.full_name }));
      void reload();
    } catch (err) {
      toast.error(errorMessage(err));
    }
  }

  return (
    <>
      <PageHeader
        title={t("Utilisateurs")}
        subtitle={t("Les membres de votre cabinet et leurs droits.")}
        actions={
          <button className="btn primary" onClick={() => setShowNew(true)}>
            <Icon name="plus" size={16} /> {t("Ajouter un utilisateur")}
          </button>
        }
      />

      <Card padded={false}>
        <table>
          <thead>
            <tr>
              <th>{t("Utilisateur")}</th>
              <th>{t("Rôle")}</th>
              <th>{t("Statut")}</th>
              <th className="num">{t("Actions")}</th>
            </tr>
          </thead>
          <tbody>
            {data?.map((u) => (
              <tr key={u.id}>
                <td>
                  <div className="cell-main">
                    <Avatar name={u.full_name} size={34} />
                    <div>
                      <div className="title">
                        {u.full_name} {u.id === user.id && <span className="tag indigo">{t("vous")}</span>}
                      </div>
                      <div className="sub">{u.email}</div>
                    </div>
                  </div>
                </td>
                <td>
                  <select
                    value={u.role}
                    disabled={u.id === user.id}
                    onChange={(e) => void update(u, { role: e.target.value }, t("Rôle de {name} : {role}", { name: u.full_name, role: ROLE_LABELS[e.target.value] }))}
                  >
                    {Object.entries(ROLE_LABELS).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <span className="row" style={{ gap: 6 }}>
                    <span className={`tag ${u.is_active ? "green" : "red"}`}>{u.is_active ? t("Actif") : t("Désactivé")}</span>
                    {u.totp_enabled ? (
                      <span className="tag indigo" title={t("Double authentification")}>
                        <Icon name="lock" size={11} /> 2FA
                      </span>
                    ) : null}
                  </span>
                </td>
                <td className="num">
                  <div className="row" style={{ justifyContent: "flex-end" }}>
                    <button className="btn sm" onClick={() => setPwdFor(u)}>
                      <Icon name="key" size={14} /> {t("Mot de passe")}
                    </button>
                    {u.totp_enabled && u.id !== user.id && (
                      <button className="btn sm" onClick={() => void reset2fa(u)} title={t("Téléphone perdu : la personne pourra la réactiver.")}>
                        <Icon name="unlink" size={14} /> {t("Retirer la 2FA")}
                      </button>
                    )}
                    {u.id !== user.id && (
                      <button
                        className={`btn sm ${u.is_active ? "danger" : ""}`}
                        onClick={() =>
                          void update(u, { is_active: !u.is_active }, u.is_active ? t("{name} désactivé", { name: u.full_name }) : t("{name} réactivé", { name: u.full_name }))
                        }
                      >
                        {u.is_active ? t("Désactiver") : t("Réactiver")}
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <div className="grid-auto mt">
        {Object.entries(ROLE_HELP).map(([k, v]) => (
          <div key={k} className="card">
            <h3>{ROLE_LABELS[k]}</h3>
            <p className="muted" style={{ margin: "6px 0 0" }}>
              {v}
            </p>
          </div>
        ))}
      </div>

      <NewUserModal
        open={showNew}
        onClose={() => setShowNew(false)}
        onCreated={() => {
          setShowNew(false);
          void reload();
        }}
      />
      <PromptModal
        open={pwdFor !== null}
        title={t("Nouveau mot de passe — {name}", { name: pwdFor?.full_name ?? "" })}
        label={t("Mot de passe (10 caractères minimum)")}
        type="password"
        minLength={10}
        confirmLabel={t("Changer le mot de passe")}
        onClose={() => setPwdFor(null)}
        onConfirm={(p) => {
          if (pwdFor) void update(pwdFor, { password: p }, t("Mot de passe modifié"));
          setPwdFor(null);
        }}
      />
    </>
  );
}

function NewUserModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: () => void }) {
  const empty = { email: "", full_name: "", role: "accountant", password: "" };
  const [form, setForm] = useState(empty);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/users", form);
      toast.success(t("{name} a été ajouté", { name: form.full_name }));
      setForm(empty);
      onCreated();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <Modal open={open} title={t("Ajouter un utilisateur")} onClose={onClose}>
      {/* autoComplete off / new-password: stops the browser from filling in the admin's own credentials */}
      <form className="stack" onSubmit={submit} autoComplete="off">
        <label className="field-label">
          {t("Nom complet")}
          <input required autoFocus name="new-user-name" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
        </label>
        <label className="field-label">
          {t("Email")}
          <input
            type="email"
            required
            name="new-user-email"
            autoComplete="off"
            value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })}
          />
        </label>
        <label className="field-label">
          {t("Rôle")}
          <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            {Object.entries(ROLE_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <span className="hint">{ROLE_HELP[form.role]}</span>
        </label>
        <label className="field-label">
          {t("Mot de passe initial")}
          <input
            type="password"
            required
            minLength={10}
            name="new-user-password"
            autoComplete="new-password"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
          />
          <span className="hint">{t("10 caractères minimum. Communiquez-le à la personne, elle pourra le faire changer.")}</span>
        </label>
        {error && <Alert kind="error">{error}</Alert>}
        <div className="modal-foot inline">
          <button type="button" className="btn ghost" onClick={onClose}>
            {t("Annuler")}
          </button>
          <button className="btn primary">
            <Icon name="check" size={16} /> {t("Créer")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
