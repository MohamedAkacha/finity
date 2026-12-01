import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import { errorMessage, useApi } from "../hooks";
import { t } from "../i18n";
import { formatDate } from "../format";
import { guessImapHost } from "../workflow";
import { Icon } from "./Icon";
import { useToast } from "./toast";
import { Alert, Card, Spinner } from "./ui";

interface Cfg {
  enabled: boolean;
  address: string;
  host: string;
  port: number;
  username: string;
  folder: string;
  has_password: boolean;
  last_check: string | null;
  last_result: Record<string, number> | null;
}

export function InboxSettings() {
  const { data, reload } = useApi<Cfg>("/inbox/settings");
  const [form, setForm] = useState<(Cfg & { password: string }) | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();

  useEffect(() => {
    if (data) setForm({ ...data, password: "" });
  }, [data]);

  if (!form) return null;

  async function run(key: string, fn: () => Promise<unknown>, ok: string) {
    setBusy(key);
    try {
      await fn();
      toast.success(ok);
      await reload();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  function save(e: FormEvent) {
    e.preventDefault();
    const { password, ...rest } = form!;
    void run(
      "save",
      () => api.put("/inbox/settings", { ...rest, port: Number(rest.port) || 993, password: password || null }),
      t("Paramètres enregistrés"),
    );
  }

  return (
    <Card title={t("Réception par e-mail")} icon="mail">
      <form id="reception" className="stack" onSubmit={save}>
        <p className="muted" style={{ margin: 0 }}>
          {t("Vos clients envoient leurs pièces à une adresse du cabinet : FINITY les importe toutes seules, rangées par client.")}
        </p>
        <Alert kind="info">
          {t("Utilisez une boîte dédiée (ex. factures@votre-cabinet.tn). Pour Gmail ou Outlook, créez un « mot de passe d'application » dans la sécurité du compte.")}
        </Alert>
        <div className="form-grid">
          <label className="field-label">
            {t("Adresse donnée aux clients")}
            <input
              type="email"
              value={form.address}
              placeholder="factures@cabinet.tn"
              onChange={(e) =>
                setForm({
                  ...form,
                  address: e.target.value,
                  host: form.host || guessImapHost(e.target.value),
                  username: form.username || e.target.value,
                })
              }
            />
          </label>
          <label className="field-label">
            {t("Serveur IMAP")}
            <input value={form.host} placeholder="imap.gmail.com" onChange={(e) => setForm({ ...form, host: e.target.value })} />
          </label>
          <label className="field-label">
            {t("Port")}
            <input type="number" value={form.port} onChange={(e) => setForm({ ...form, port: Number(e.target.value) })} />
          </label>
          <label className="field-label">
            {t("Utilisateur")}
            <input value={form.username} autoComplete="off" onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </label>
          <label className="field-label">
            {t("Mot de passe (d'application)")}
            <input
              type="password"
              autoComplete="new-password"
              value={form.password}
              placeholder={form.has_password ? t("•••••• (enregistré)") : ""}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
            />
          </label>
          <label className="field-label">
            {t("Dossier")}
            <input value={form.folder} onChange={(e) => setForm({ ...form, folder: e.target.value })} />
          </label>
        </div>
        <label className="check">
          <input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
          {t("Vérifier la boîte toutes les 2 minutes")}
        </label>
        {form.last_check && (
          <p className="muted small" style={{ margin: 0 }}>
            {t("Dernière vérification : {date}", { date: formatDate(form.last_check) })}
            {form.last_result?.imported ? ` · ${t("{n} e-mail(s) importé(s)", { n: form.last_result.imported })}` : ""}
          </p>
        )}
        <div className="row">
          <button className="btn primary" disabled={!!busy}>
            {busy === "save" ? <Spinner /> : <Icon name="check" size={16} />} {t("Enregistrer")}
          </button>
          <button
            type="button"
            className="btn"
            disabled={!!busy || !data?.has_password}
            onClick={() =>
              void run(
                "test",
                async () => {
                  const r = await api.post<{ unread: number }>("/inbox/test");
                  toast.info(t("{n} e-mail(s) non lu(s) dans la boîte", { n: r.unread }));
                },
                t("Connexion réussie"),
              )
            }
          >
            {busy === "test" ? <Spinner /> : <Icon name="link" size={16} />} {t("Tester la connexion")}
          </button>
          <button
            type="button"
            className="btn ghost"
            disabled={!!busy || !data?.enabled}
            onClick={() => void run("check", () => api.post("/inbox/check"), t("Vérification lancée"))}
          >
            <Icon name="refresh" size={16} /> {t("Vérifier maintenant")}
          </button>
        </div>
      </form>
    </Card>
  );
}
