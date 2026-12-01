import { FormEvent, useState } from "react";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { Alert, Spinner } from "../components/ui";
import { errorMessage } from "../hooks";
import { getLang, setLang, t } from "../i18n";

const POINTS = [
  { icon: "zap", text: t("Saisie automatique des factures, avoirs, retenues et relevés bancaires") },
  { icon: "check", text: t("Contrôles comptables : TVA, totaux, doublons, matricules") },
  { icon: "code", text: t("Lecture directe des factures électroniques El Fatoora") },
  { icon: "link", text: t("Rapprochement bancaire automatique avec les factures") },
  { icon: "audit", text: t("Vous validez chaque écriture, tout est tracé") },
] as const;

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mfaToken) {
        await api.loginMfa(mfaToken, code);
        location.href = "/";
        return;
      }
      const r = await api.login(email, password);
      if ("mfaToken" in r) {
        setMfaToken(r.mfaToken);
        setBusy(false);
        return;
      }
      location.href = "/";
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
      if (mfaToken) setCode("");
    }
  }

  return (
    <div className="auth">
      <div className="auth-side">
        <div className="brand" style={{ padding: 0 }}>
          <div className="logo">F</div>
          <div className="brand-name">
            FINITY <span>AI</span>
          </div>
        </div>
        <h2>
          {t("La saisie comptable,")} <span>{t("sans la saisie.")}</span>
        </h2>
        <ul>
          {POINTS.map((p) => (
            <li key={p.text}>
              <Icon name={p.icon} size={18} /> {p.text}
            </li>
          ))}
        </ul>
        <div className="small" style={{ color: "#6b7491" }}>
          © {new Date().getFullYear()} FINITY AI · {t("Conçu en Tunisie")}
        </div>
      </div>

      <div className="auth-form">
        <div className="seg auth-lang" role="group">
          <button type="button" className={getLang() === "fr" ? "on" : ""} onClick={() => getLang() !== "fr" && setLang("fr")}>
            Français
          </button>
          <button type="button" className={getLang() === "ar" ? "on" : ""} onClick={() => getLang() !== "ar" && setLang("ar")}>
            العربية
          </button>
        </div>
        {mfaToken ? (
          <form className="stack" onSubmit={submit}>
            <div>
              <div className="mfa-icon">
                <Icon name="lock" size={22} />
              </div>
              <h1>{t("Vérification en deux étapes")}</h1>
              <p className="muted" style={{ margin: "6px 0 0" }}>
                {t("Entrez le code à 6 chiffres affiché dans votre application d'authentification.")}
              </p>
            </div>
            <input
              className="otp-input"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={7}
              placeholder="000000"
              value={code}
              autoFocus
              onChange={(e) => setCode(e.target.value.replace(/[^0-9 ]/g, ""))}
            />
            {error && <Alert kind="error">{error}</Alert>}
            <button className="btn primary" disabled={busy || code.replace(/ /g, "").length !== 6} style={{ justifyContent: "center", padding: "10px 14px" }}>
              {busy ? <Spinner /> : <Icon name="check" size={16} />} {t("Vérifier")}
            </button>
            <button
              type="button"
              className="btn ghost"
              style={{ justifyContent: "center" }}
              onClick={() => {
                setMfaToken(null);
                setCode("");
                setError(null);
              }}
            >
              {t("Retour")}
            </button>
            <p className="muted small" style={{ textAlign: "center", margin: 0 }}>
              {t("Téléphone perdu ? L'administrateur du cabinet peut désactiver la double authentification.")}
            </p>
          </form>
        ) : (
        <form className="stack" onSubmit={submit}>
          <div>
            <h1>{t("Connexion")}</h1>
            <p className="muted" style={{ margin: "6px 0 0" }}>
              {t("Accédez à l'espace de votre cabinet")}
            </p>
          </div>
          <label className="field-label">
            {t("Email professionnel")}
            <div className="input-icon">
              <Icon name="mail" size={16} />
              <input
                type="email"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoFocus
                style={{ width: "100%" }}
              />
            </div>
          </label>
          <label className="field-label">
            {t("Mot de passe")}
            <div className="input-icon">
              <Icon name="lock" size={16} />
              <input
                type={show ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                style={{ width: "100%", paddingInlineEnd: 40 }}
              />
              <button
                type="button"
                className="icon-btn"
                style={{ position: "absolute", insetInlineEnd: 4, top: 3 }}
                onClick={() => setShow((v) => !v)}
                aria-label={t("Afficher le mot de passe")}
              >
                <Icon name="eye" size={16} />
              </button>
            </div>
          </label>
          {error && <Alert kind="error">{error}</Alert>}
          <button className="btn primary" disabled={busy} style={{ justifyContent: "center", padding: "10px 14px" }}>
            {busy ? <Spinner /> : <Icon name="arrowRight" size={16} />}
            {busy ? t("Connexion…") : t("Se connecter")}
          </button>
          <p className="muted small" style={{ textAlign: "center", margin: 0 }}>
            {t("Mot de passe oublié ? Contactez l'administrateur de votre cabinet.")}
          </p>
        </form>
        )}
      </div>
    </div>
  );
}
