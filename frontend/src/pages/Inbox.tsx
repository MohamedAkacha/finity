import { useState } from "react";
import { Link } from "react-router-dom";
import { api, User } from "../api";
import { Icon, fileIcon } from "../components/Icon";
import { useToast } from "../components/toast";
import { Alert, Card, EmptyState, PageHeader, Spinner, Tabs } from "../components/ui";
import { refreshCounters } from "../events";
import { formatDate } from "../format";
import { errorMessage, useApi } from "../hooks";
import { t } from "../i18n";
import { ClientRow } from "./Clients";

interface Message {
  id: string;
  sender: string;
  subject: string;
  received_at: string | null;
  status: "imported" | "unassigned" | "no_attachment" | "ignored";
  client_id: string | null;
  client_name: string | null;
  batch_id: string | null;
  attachments: { name: string; size: number }[];
}

interface Addresses {
  enabled: boolean;
  address: string;
  clients: { id: string; name: string; address: string | null }[];
}

type Tab = "unassigned" | "imported" | "";

const STATUS: Record<Message["status"], { label: string; cls: string }> = {
  imported: { label: t("Importé"), cls: "green" },
  unassigned: { label: t("À classer"), cls: "amber" },
  no_attachment: { label: t("Sans pièce jointe"), cls: "" },
  ignored: { label: t("Ignoré"), cls: "" },
};

export default function Inbox({ user }: { user: User }) {
  const [tab, setTab] = useState<Tab>("unassigned");
  const { data, error, loading, reload } = useApi<Message[]>(`/inbox${tab ? `?status=${tab}` : ""}`, [tab]);
  const addresses = useApi<Addresses>("/inbox/addresses");
  const clients = useApi<ClientRow[]>("/clients");
  const [showAddresses, setShowAddresses] = useState(false);
  const toast = useToast();

  return (
    <>
      <PageHeader
        title={t("Boîte de réception")}
        subtitle={t("Les pièces envoyées par e-mail par vos clients, importées automatiquement.")}
        actions={
          <button className="btn" onClick={() => setShowAddresses((v) => !v)}>
            <Icon name="mail" size={16} /> {t("Adresses des clients")}
          </button>
        }
      />

      {addresses.data && !addresses.data.enabled && (
        <Alert kind="info">
          <span className="row" style={{ gap: 10 }}>
            <span style={{ flex: 1 }}>{t("La réception par e-mail n'est pas encore activée pour votre cabinet.")}</span>
            {user.role === "admin" && (
              <Link to="/settings#reception" className="btn sm primary">
                <Icon name="settings" size={14} /> {t("Configurer")}
              </Link>
            )}
          </span>
        </Alert>
      )}

      {showAddresses && addresses.data && (
        <Card title={t("Adresse à donner à chaque client")} icon="mail" className="mt" padded={false}>
          <table>
            <tbody>
              {addresses.data.clients.map((c) => (
                <tr key={c.id}>
                  <td>{c.name}</td>
                  <td className="mono">{c.address ?? <span className="muted">—</span>}</td>
                  <td className="num">
                    {c.address && (
                      <button
                        className="btn sm ghost"
                        onClick={() => {
                          void navigator.clipboard?.writeText(c.address!);
                          toast.success(t("Adresse copiée"));
                        }}
                      >
                        <Icon name="documents" size={14} /> {t("Copier")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Card padded={false} className="mt">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          items={[
            { value: "unassigned", label: t("À classer") },
            { value: "imported", label: t("Importés") },
            { value: "", label: t("Tous") },
          ]}
        />
        {error && <Alert kind="error">{error}</Alert>}
        {loading && !data ? (
          <div className="empty">
            <Spinner size={22} />
          </div>
        ) : !data || data.length === 0 ? (
          <EmptyState
            icon="inbox"
            title={tab === "unassigned" ? t("Rien à classer") : t("Aucun e-mail reçu")}
            text={t("Les e-mails dont l'expéditeur n'est pas reconnu attendent ici que vous choisissiez le client.")}
          />
        ) : (
          <div className="mail-list">
            {data.map((m) => (
              <MailRow
                key={m.id}
                m={m}
                clients={clients.data ?? []}
                onDone={() => {
                  void reload();
                  refreshCounters();
                }}
              />
            ))}
          </div>
        )}
      </Card>
    </>
  );
}

function MailRow({ m, clients, onDone }: { m: Message; clients: ClientRow[]; onDone: () => void }) {
  const [clientId, setClientId] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const st = STATUS[m.status];

  async function act(path: string, body: unknown, ok: string) {
    setBusy(true);
    try {
      await api.post(path, body);
      toast.success(ok);
      onDone();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mail-row">
      <div className="mail-icon">
        <Icon name="mail" size={18} />
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div className="row" style={{ gap: 8 }}>
          <strong className="mail-subject">{m.subject || t("(sans objet)")}</strong>
          <span className={`tag ${st.cls}`}>{st.label}</span>
        </div>
        <div className="muted small mail-from">
          <bdi>{m.sender}</bdi> · <bdi>{formatDate(m.received_at)}</bdi>
          {m.client_name && (
            <>
              {" · "}
              <bdi>{m.client_name}</bdi>
            </>
          )}
        </div>
        <div className="row" style={{ gap: 6, marginTop: 6 }}>
          {m.attachments.map((a) => (
            <span key={a.name} className="tag">
              <Icon name={fileIcon(a.name)} size={12} /> {a.name}
            </span>
          ))}
        </div>
      </div>
      {m.status === "unassigned" && (
        <div className="row" style={{ flexWrap: "nowrap" }}>
          <select value={clientId} onChange={(e) => setClientId(e.target.value)}>
            <option value="">{t("— Choisir un client —")}</option>
            {clients.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <button
            className="btn primary sm"
            disabled={busy || !clientId}
            onClick={() => void act(`/inbox/${m.id}/assign`, { client_id: clientId }, t("Pièces importées"))}
          >
            <Icon name="upload" size={14} /> {t("Importer")}
          </button>
          <button className="btn ghost sm" disabled={busy} onClick={() => void act(`/inbox/${m.id}/ignore`, {}, t("E-mail ignoré"))}>
            {t("Ignorer")}
          </button>
        </div>
      )}
      {m.status === "imported" && m.client_id && (
        <Link to={`/documents?client_id=${m.client_id}`} className="btn sm">
          <Icon name="documents" size={14} /> {t("Voir les documents")}
        </Link>
      )}
    </div>
  );
}
