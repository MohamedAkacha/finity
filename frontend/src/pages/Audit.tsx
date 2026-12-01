import { Fragment, useState } from "react";
import { Icon } from "../components/Icon";
import { Avatar, Card, EmptyState, PageHeader } from "../components/ui";
import { useApi } from "../hooks";
import { locale, t } from "../i18n";

interface AuditPage {
  total: number;
  items: {
    id: string;
    user: string | null;
    action: string;
    object_type: string;
    object_id: string | null;
    before: unknown;
    after: unknown;
    ip: string | null;
    created_at: string;
  }[];
}

const ACTION_LABELS: Record<string, string> = {
  "auth.login": t("Connexion"),
  "documents.upload": t("Import de documents"),
  "document.view": t("Consultation d'un document"),
  "document.download": t("Téléchargement d'un original"),
  "document.correct": t("Correction de données"),
  "document.entries_edit": t("Modification d'écritures"),
  "document.approve": t("Approbation"),
  "document.reject": t("Rejet"),
  "document.reprocess": t("Retraitement"),
  "export.create": t("Export"),
  "export.download": t("Téléchargement d'export"),
  "user.create": t("Création d'utilisateur"),
  "user.update": "Modification d'utilisateur",
  "client.create": t("Création de client"),
  "client.update": t("Modification de client"),
  "client.accounts_import": t("Import du plan comptable"),
  "partner.update": t("Modification de partenaire"),
  "settings.update": t("Modification des paramètres"),
  "reconciliation.match": t("Rapprochement bancaire"),
  "reconciliation.unmatch": t("Annulation de rapprochement"),
};
const FILTERS: [string, string][] = [
  ["", t("Toutes les actions")],
  ["auth.login", t("Connexions")],
  ["document.", t("Documents")],
  ["documents.upload", t("Imports")],
  ["export.", t("Exports")],
  ["user.", t("Utilisateurs")],
  ["client.", t("Clients")],
  ["settings.update", t("Paramètres")],
  ["reconciliation.", t("Rapprochement bancaire")],
];

function tagFor(action: string) {
  if (action.includes("approve")) return "green";
  if (action.includes("reject") || action.includes("entries_edit")) return "red";
  if (action.includes("correct") || action.includes("update")) return "amber";
  return "indigo";
}

export default function Audit() {
  const [action, setAction] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const qs = new URLSearchParams({ page: String(page) });
  if (action) qs.set("action", action);
  if (from) qs.set("date_from", from);
  if (to) qs.set("date_to", to);
  const { data } = useApi<AuditPage>(`/audit?${qs}`);

  return (
    <>
      <PageHeader title={t("Journal d'audit")} subtitle={t("Toutes les actions effectuées dans votre cabinet. Ce journal ne peut pas être modifié.")} />
      <Card padded={false}>
        <div className="toolbar">
          <select
            value={action}
            onChange={(e) => {
              setAction(e.target.value);
              setPage(1);
            }}
          >
            {FILTERS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
          <label className="row small muted">
            {t("Du")} <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label className="row small muted">
            {t("Au")} <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
          <div className="spacer" />
          <span className="muted small">{t("{n} événement(s)", { n: data?.total ?? 0 })}</span>
        </div>
        {data && data.items.length === 0 ? (
          <EmptyState icon="audit" title={t("Aucun événement")} />
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t("Date")}</th>
                <th>{t("Utilisateur")}</th>
                <th>{t("Action")}</th>
                <th>{t("Adresse IP")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data?.items.map((a) => (
                <Fragment key={a.id}>
                  <tr className="clickable" onClick={() => setOpen(open === a.id ? null : a.id)}>
                    <td className="muted">{new Date(a.created_at).toLocaleString(locale())}</td>
                    <td>
                      <div className="cell-main">
                        <Avatar name={a.user ?? t("Système")} size={26} />
                        {a.user ?? t("Système")}
                      </div>
                    </td>
                    <td>
                      <span className={`tag ${tagFor(a.action)}`}>{ACTION_LABELS[a.action] ?? a.action}</span>
                    </td>
                    <td className="mono muted">{a.ip}</td>
                    <td className="num">
                      <Icon name={open === a.id ? "chevronDown" : "chevronRight"} size={15} className="muted" />
                    </td>
                  </tr>
                  {open === a.id && (
                    <tr>
                      <td colSpan={5} style={{ background: "var(--surface-2)" }}>
                        <div className="grid-2">
                          <div>
                            <div className="field-label" style={{ marginBottom: 6 }}>
                              {t("Avant")}
                            </div>
                            <pre className="json">{JSON.stringify(a.before, null, 2) ?? "—"}</pre>
                          </div>
                          <div>
                            <div className="field-label" style={{ marginBottom: 6 }}>
                              {t("Après")}
                            </div>
                            <pre className="json">{JSON.stringify(a.after, null, 2) ?? "—"}</pre>
                          </div>
                        </div>
                        <p className="muted small" style={{ margin: "8px 0 0" }}>
                          Objet : {a.object_type} {a.object_id}
                        </p>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
        {data && data.total > 50 && (
          <div className="table-foot">
            <div className="spacer" />
            <button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              <Icon name="chevronLeft" size={14} /> {t("Précédent")}
            </button>
            <button className="btn sm" disabled={page * 50 >= data.total} onClick={() => setPage(page + 1)}>
              {t("Suivant")} <Icon name="chevronRight" size={14} />
            </button>
          </div>
        )}
      </Card>
    </>
  );
}
