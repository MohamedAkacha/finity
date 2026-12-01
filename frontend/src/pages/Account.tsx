import { FormEvent, useState } from "react";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { useToast } from "../components/toast";
import { Alert, Avatar, Card, PageHeader, Spinner } from "../components/ui";
import { ROLE_LABELS } from "../format";
import { errorMessage, useApi } from "../hooks";
import { t } from "../i18n";

interface Me extends User {
  totp_enabled: boolean;
}

interface Setup {
  secret: string;
  uri: string;
  qr_svg: string | null;
}

/** Groups of 4 characters, easier to type into an authenticator app. */
export function formatSecret(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

export default function Account() {
  const me = useApi<Me>("/auth/me");
  const toast = useToast();
  const [setup, setSetup] = useState<Setup | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [disable, setDisable] = useState({ password: "", code: "" });
  const [pwd, setPwd] = useState({ current_password: "", new_password: "", confirm: "" });

  async function run(fn: () => Promise<unknown>, success: string) {
    setBusy(true);
    try {
      await fn();
      toast.success(success);
      await me.reload();
      return true;
    } catch (e) {
      toast.error(errorMessage(e));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function startSetup() {
    setBusy(true);
    try {
      setSetup(await api.post<Setup>("/auth/2fa/setup"));
      setCode("");
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function enable(e: FormEvent) {
    e.preventDefault();
    if (await run(() => api.post("/auth/2fa/enable", { code }), t("Double authentification activée"))) setSetup(null);
  }

  async function turnOff(e: FormEvent) {
    e.preventDefault();
    if (await run(() => api.post("/auth/2fa/disable", disable), t("Double authentification désactivée")))
      setDisable({ password: "", code: "" });
  }

  async function changePassword(e: FormEvent) {
    e.preventDefault();
    if (pwd.new_password !== pwd.confirm) {
      toast.error(t("Les deux mots de passe ne correspondent pas"));
      return;
    }
    const ok = await run(
      () => api.post("/auth/password", { current_password: pwd.current_password, new_password: pwd.new_password }),
      t("Mot de passe modifié"),
    );
    if (ok) setPwd({ current_password: "", new_password: "", confirm: "" });
  }

  if (me.error) return <Alert kind="error">{me.error}</Alert>;
  if (!me.data) return <Spinner size={22} />;
  const u = me.data;

  return (
    <>
      <PageHeader title={t("Mon compte")} subtitle={t("Vos informations et la sécurité de votre accès.")} />
      <div className="grid-2">
        <Card title={t("Profil")} icon="users">
          <div className="row" style={{ gap: 14 }}>
            <Avatar name={u.full_name} size={52} />
            <div>
              <div style={{ fontWeight: 700, fontSize: 16 }}>{u.full_name}</div>
              <div className="muted">{u.email}</div>
              <span className="tag indigo" style={{ marginTop: 6 }}>
                {ROLE_LABELS[u.role] ?? u.role}
              </span>
            </div>
          </div>
        </Card>

        <Card title={t("Double authentification")} icon="lock">
          {u.totp_enabled ? (
            <form className="stack" onSubmit={turnOff}>
              <Alert kind="success">
                {t("Active : un code de votre téléphone est demandé à chaque connexion.")}
              </Alert>
              <div className="form-grid">
                <label className="field-label">
                  {t("Mot de passe")}
                  <input
                    type="password"
                    autoComplete="current-password"
                    value={disable.password}
                    onChange={(e) => setDisable({ ...disable, password: e.target.value })}
                  />
                </label>
                <label className="field-label">
                  {t("Code à 6 chiffres")}
                  <input
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    value={disable.code}
                    onChange={(e) => setDisable({ ...disable, code: e.target.value })}
                  />
                </label>
              </div>
              <div className="row">
                <button className="btn danger" disabled={busy || !disable.password || !disable.code}>
                  <Icon name="unlink" size={16} /> {t("Désactiver")}
                </button>
              </div>
            </form>
          ) : setup ? (
            <form className="stack" onSubmit={enable}>
              <ol className="steps-list">
                <li>{t("Installez Google Authenticator ou Microsoft Authenticator sur votre téléphone.")}</li>
                <li>{t("Scannez ce code QR avec l'application (ou saisissez la clé).")}</li>
                <li>{t("Entrez le code à 6 chiffres affiché pour confirmer.")}</li>
              </ol>
              <div className="qr-box">
                {setup.qr_svg && (
                  <img alt="QR" width={180} height={180} src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(setup.qr_svg)}`} />
                )}
                <div>
                  <div className="muted small">{t("Clé à saisir manuellement")}</div>
                  <code className="secret">{formatSecret(setup.secret)}</code>
                </div>
              </div>
              <div className="row">
                <input
                  className="otp-input"
                  style={{ maxWidth: 220, fontSize: 22 }}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  placeholder="000000"
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/[^0-9 ]/g, ""))}
                />
                <button className="btn primary" disabled={busy || code.replace(/ /g, "").length !== 6}>
                  <Icon name="check" size={16} /> {t("Activer")}
                </button>
                <button type="button" className="btn ghost" onClick={() => setSetup(null)}>
                  {t("Annuler")}
                </button>
              </div>
            </form>
          ) : (
            <div className="stack">
              <p className="muted" style={{ margin: 0 }}>
                {t("Protégez l'accès aux données de vos clients : même avec votre mot de passe, personne ne peut se connecter sans votre téléphone.")}
              </p>
              <div className="row">
                <button className="btn primary" disabled={busy} onClick={() => void startSetup()}>
                  <Icon name="lock" size={16} /> {t("Activer la double authentification")}
                </button>
              </div>
            </div>
          )}
        </Card>
      </div>

      <Card title={t("Changer le mot de passe")} icon="key" className="mt">
        <form className="stack" onSubmit={changePassword}>
          <div className="form-grid">
            <label className="field-label">
              {t("Mot de passe actuel")}
              <input
                type="password"
                autoComplete="current-password"
                value={pwd.current_password}
                onChange={(e) => setPwd({ ...pwd, current_password: e.target.value })}
              />
            </label>
            <label className="field-label">
              {t("Nouveau mot de passe (10 caractères minimum)")}
              <input
                type="password"
                autoComplete="new-password"
                value={pwd.new_password}
                onChange={(e) => setPwd({ ...pwd, new_password: e.target.value })}
              />
            </label>
            <label className="field-label">
              {t("Confirmer le nouveau mot de passe")}
              <input
                type="password"
                autoComplete="new-password"
                value={pwd.confirm}
                onChange={(e) => setPwd({ ...pwd, confirm: e.target.value })}
              />
            </label>
          </div>
          <div className="row">
            <button className="btn primary" disabled={busy || pwd.new_password.length < 10 || !pwd.current_password}>
              <Icon name="check" size={16} /> {t("Enregistrer")}
            </button>
          </div>
        </form>
      </Card>
    </>
  );
}
