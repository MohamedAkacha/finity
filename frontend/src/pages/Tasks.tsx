import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, User } from "../api";
import { Icon } from "../components/Icon";
import { useToast } from "../components/toast";
import { ConfirmModal, EmptyState, Modal, PageHeader, Spinner, Tabs, Card } from "../components/ui";
import { formatDate } from "../format";
import { errorMessage, useApi } from "../hooks";
import { t } from "../i18n";
import { autoTaskTitle, groupTasks, TaskBucket } from "../workflow";
import { ClientRow } from "./Clients";

type Status = "todo" | "doing" | "done";
type Scope = "mine" | "all" | "unassigned";
interface Task {
  id: string;
  title: string;
  note: string | null;
  status: Status;
  kind: "manual" | "deadline" | "review" | "missing";
  auto: boolean;
  auto_key: string | null;
  link: string | null;
  due_date: string | null;
  bucket: TaskBucket;
  client: { id: string; name: string | null } | null;
  assigned_to: { id: string; name: string | null } | null;
}
interface Person {
  id: string;
  name: string;
}

const STATUS: Record<Status, string> = { todo: t("À faire"), doing: t("En cours"), done: t("Terminée") };
const GROUP: Record<TaskBucket, string> = {
  late: t("En retard"),
  today: t("Aujourd'hui"),
  week: t("Cette semaine"),
  later: t("Plus tard"),
  none: t("Sans échéance"),
  done: t("Terminées (14 derniers jours)"),
};
const KIND: Record<string, string> = {
  deadline: t("Échéance fiscale"),
  review: t("Révision"),
  missing: t("Pièces manquantes"),
};

export default function Tasks({ user }: { user: User }) {
  const manager = user.role !== "staff";
  const [scope, setScope] = useState<Scope>("mine");
  const [showDone, setShowDone] = useState(false);
  const { data, loading, reload } = useApi<{ items: Task[]; mine_open: number; late: number }>(
    `/tasks?scope=${scope}&include_done=${showDone}`,
    [scope, showDone],
  );
  const people = useApi<{ items: Person[] }>("/tasks/people");
  const clients = useApi<ClientRow[]>("/clients");
  const [creating, setCreating] = useState(false);
  const [removing, setRemoving] = useState<Task | null>(null);
  const toast = useToast();

  async function patch(task: Task, body: Record<string, unknown>, message?: string) {
    try {
      await api.patch(`/tasks/${task.id}`, body);
      if (message) toast.success(message);
      await reload();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function remove(task: Task) {
    setRemoving(null);
    try {
      await api.del(`/tasks/${task.id}`);
      toast.success(t("Tâche supprimée"));
      await reload();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  const groups = groupTasks(data?.items ?? []);

  return (
    <>
      <PageHeader
        title={t("Tâches")}
        subtitle={t("Le travail de l'équipe : vos tâches, et celles que FINITY crée à partir des échéances, des pièces à réviser et des pièces manquantes.")}
        actions={
          <button className="btn primary" onClick={() => setCreating(true)}>
            <Icon name="plus" size={16} /> {t("Nouvelle tâche")}
          </button>
        }
      />
      {data && (
        <div className="grid-auto">
          <div className="stat-card">
            <div className="stat-label">{t("Mes tâches ouvertes")}</div>
            <div className="stat-value">{data.mine_open}</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">{t("En retard (dans cette liste)")}</div>
            <div className="stat-value" style={{ color: data.late ? "var(--red)" : undefined }}>{data.late}</div>
          </div>
        </div>
      )}
      <Card padded={false} className="mt">
        {manager && (
          <Tabs<Scope>
            value={scope}
            onChange={setScope}
            items={[
              { value: "mine", label: t("Mes tâches") },
              { value: "all", label: t("Toute l'équipe") },
              { value: "unassigned", label: t("Non attribuées") },
            ]}
          />
        )}
        <div className="toolbar">
          <label className="check">
            <input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} />
            {t("Afficher les tâches terminées")}
          </label>
        </div>
        {loading && !data ? (
          <div className="empty">
            <Spinner size={22} />
          </div>
        ) : groups.length === 0 ? (
          <EmptyState icon="task" title={t("Aucune tâche")} text={t("Tout est à jour pour le moment.")} />
        ) : (
          groups.map((g) => (
            <div key={g.bucket}>
              <div className={`task-group ${g.bucket}`}>
                {GROUP[g.bucket]} <span className="count">{g.items.length}</span>
              </div>
              {g.items.map((task) => (
                <div key={task.id} className={`task-row ${task.status}`}>
                  <button
                    className={`task-check ${task.status === "done" ? "on" : ""}`}
                    aria-label={t("Marquer terminée")}
                    onClick={() => void patch(task, { status: task.status === "done" ? "todo" : "done" }, task.status === "done" ? undefined : t("Tâche terminée"))}
                  >
                    {task.status === "done" && <Icon name="check" size={13} strokeWidth={2.6} />}
                  </button>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="title">
                      {autoTaskTitle(task)}
                      {task.auto && (
                        <span className="tag indigo" style={{ marginInlineStart: 8 }}>
                          <Icon name="sparkles" size={11} /> {KIND[task.kind] ?? t("Auto")}
                        </span>
                      )}
                    </div>
                    <div className="muted small">
                      {task.client && (
                        <>
                          <Link to={`/clients/${task.client.id}`}>
                            <bdi>{task.client.name}</bdi>
                          </Link>
                          {" · "}
                        </>
                      )}
                      {task.due_date ? t("Échéance {date}", { date: formatDate(task.due_date) }) : t("Sans échéance")}
                      {!manager || scope === "mine" ? null : (
                        <>
                          {" · "}
                          <bdi>{task.assigned_to?.name ?? t("Non attribuée")}</bdi>
                        </>
                      )}
                      {task.note && <div className="task-note">{task.note}</div>}
                    </div>
                  </div>
                  {task.link && (
                    <Link className="btn sm" to={task.link}>
                      <Icon name="eye" size={14} /> {t("Ouvrir")}
                    </Link>
                  )}
                  {manager && (
                    <select
                      className="status-select"
                      value={task.assigned_to?.id ?? ""}
                      aria-label={t("Attribuée à")}
                      onChange={(e) => void patch(task, { assigned_to: e.target.value || null }, t("Tâche attribuée"))}
                    >
                      <option value="">{t("— Non attribuée —")}</option>
                      {people.data?.items.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  )}
                  <select
                    className={`status-select ${task.status === "done" ? "filed" : task.status === "doing" ? "prepared" : "todo"}`}
                    value={task.status}
                    onChange={(e) => void patch(task, { status: e.target.value })}
                  >
                    {(Object.keys(STATUS) as Status[]).map((s) => (
                      <option key={s} value={s}>
                        {STATUS[s]}
                      </option>
                    ))}
                  </select>
                  {manager && !task.auto && (
                    <button className="icon-btn" aria-label={t("Supprimer")} onClick={() => setRemoving(task)}>
                      <Icon name="trash" size={15} />
                    </button>
                  )}
                </div>
              ))}
            </div>
          ))
        )}
      </Card>
      <NewTask
        open={creating}
        manager={manager}
        me={user.id}
        people={people.data?.items ?? []}
        clients={clients.data ?? []}
        onClose={() => setCreating(false)}
        onCreated={() => {
          setCreating(false);
          toast.success(t("Tâche ajoutée"));
          void reload();
        }}
      />
      <ConfirmModal
        open={!!removing}
        title={t("Supprimer la tâche ?")}
        text={removing?.title}
        danger
        confirmLabel={t("Supprimer")}
        onClose={() => setRemoving(null)}
        onConfirm={() => removing && void remove(removing)}
      />
    </>
  );
}

function NewTask({
  open,
  manager,
  me,
  people,
  clients,
  onClose,
  onCreated,
}: {
  open: boolean;
  manager: boolean;
  me: string;
  people: Person[];
  clients: ClientRow[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const [form, setForm] = useState({ title: "", client_id: "", assigned_to: me, due_date: "", note: "" });
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post("/tasks", {
        title: form.title.trim(),
        client_id: form.client_id || null,
        assigned_to: form.assigned_to || null,
        due_date: form.due_date || null,
        note: form.note.trim() || null,
      });
      setForm({ title: "", client_id: "", assigned_to: me, due_date: "", note: "" });
      onCreated();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} title={t("Nouvelle tâche")} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <label className="field-label">
          {t("Tâche")}
          <input autoFocus required minLength={2} maxLength={300} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
        </label>
        <div className="form-grid">
          <label className="field-label">
            {t("Client")}
            <select value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })}>
              <option value="">{t("— Aucun —")}</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            {t("Échéance")}
            <input type="date" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} />
          </label>
          {manager && (
            <label className="field-label">
              {t("Attribuée à")}
              <select value={form.assigned_to} onChange={(e) => setForm({ ...form, assigned_to: e.target.value })}>
                <option value="">{t("— Non attribuée —")}</option>
                {people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <label className="field-label">
          {t("Note")}
          <textarea rows={3} maxLength={2000} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        </label>
        <div className="modal-foot inline">
          <button type="button" className="btn ghost" onClick={onClose}>
            {t("Annuler")}
          </button>
          <button className="btn primary" disabled={busy}>
            {t("Ajouter")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
