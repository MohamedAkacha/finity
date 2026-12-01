import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api";
import { REFRESH_EVENT } from "../events";
import { t } from "../i18n";
import { autoTaskTitle, unseenCount } from "../workflow";
import { Icon, IconName } from "./Icon";

interface Note {
  id: string;
  kind: "to_review" | "failed" | "stuck" | "credits" | "deadline" | "task" | "subscription";
  title?: string;
  task_kind?: string;
  auto_key?: string | null;
  code?: string;
  period?: string;
  due?: string;
  days_left?: number;
  filename?: string;
  client?: string | null;
  balance?: number;
  link: string;
  at: string;
}

const SEEN_KEY = "finity.notifications.seen";
const ICON: Record<Note["kind"], IconName> = {
  to_review: "eye",
  failed: "alert",
  stuck: "clock",
  credits: "credits",
  subscription: "lock",
  deadline: "calendar",
  task: "task",
};
const OBLIGATION: Record<string, string> = {
  monthly: t("Déclaration mensuelle"),
  acompte: t("Acompte provisionnel"),
  is_annual: t("Déclaration annuelle de l'IS"),
  irpp_annual: t("Déclaration annuelle de l'IRPP"),
};

function text(n: Note): string {
  switch (n.kind) {
    case "to_review":
      return t("{file} est prêt à réviser", { file: n.filename ?? "" });
    case "failed":
      return t("Échec du traitement : {file}", { file: n.filename ?? "" });
    case "stuck":
      return t("Traitement bloqué : {file}", { file: n.filename ?? "" });
    case "credits":
      return t("Crédits presque épuisés : {n} restants. Ajoutez une recharge.", { n: n.balance ?? 0 });
    case "subscription":
      return (n.days_left ?? 0) < 0
        ? t("Abonnement expiré : consultation et export uniquement")
        : t("Abonnement : se termine dans {n} jour(s)", { n: n.days_left ?? 0 });
    case "task": {
      const title = autoTaskTitle({ kind: n.task_kind ?? "manual", title: n.title ?? "", auto_key: n.auto_key });
      return (n.days_left ?? 0) < 0
        ? t("Tâche en retard : {title}", { title })
        : t("Tâche à faire bientôt : {title}", { title });
    }
    case "deadline":
      return (n.days_left ?? 0) < 0
        ? t("{what} en retard ({period})", { what: OBLIGATION[n.code ?? ""] ?? "", period: n.period ?? "" })
        : t("{what} ({period}) : dans {n} jour(s)", { what: OBLIGATION[n.code ?? ""] ?? "", period: n.period ?? "", n: n.days_left ?? 0 });
  }
}

function readSeen(): string | null {
  try {
    return localStorage.getItem(SEEN_KEY);
  } catch {
    return null;
  }
}

export function Notifications() {
  const [items, setItems] = useState<Note[]>([]);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState<string | null>(readSeen());
  const navigate = useNavigate();
  const location = useLocation();
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .get<{ items: Note[] }>("/workflow/notifications")
        .then((r) => alive && setItems(r.items))
        .catch(() => undefined);
    void load();
    const timer = setInterval(load, 30000);
    window.addEventListener(REFRESH_EVENT, load);
    return () => {
      alive = false;
      clearInterval(timer);
      window.removeEventListener(REFRESH_EVENT, load);
    };
  }, [location.pathname]);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);

  const unseen = unseenCount(items, seen);

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next && items.length) {
      const latest = items.map((i) => i.at).sort().at(-1) ?? new Date().toISOString();
      try {
        localStorage.setItem(SEEN_KEY, latest);
      } catch {
        /* private mode */
      }
      setTimeout(() => setSeen(latest), 1500);
    }
  }

  return (
    <div className="notif" ref={box}>
      <button type="button" className="icon-btn theme-btn" title={t("Notifications")} onClick={toggle}>
        <Icon name="bell" size={17} />
        {unseen > 0 && <span className="notif-dot">{unseen > 9 ? "9+" : unseen}</span>}
      </button>
      {open && (
        <div className="notif-panel">
          <div className="notif-head">{t("Notifications")}</div>
          {items.length === 0 ? (
            <div className="notif-empty">
              <Icon name="check" size={18} /> {t("Rien de nouveau. Tout est sous contrôle.")}
            </div>
          ) : (
            items.map((n) => (
              <button
                key={n.id}
                className={`notif-item ${n.kind} ${seen && n.at <= seen ? "" : "new"}`}
                onClick={() => {
                  setOpen(false);
                  navigate(n.link);
                }}
              >
                <span className="notif-icon">
                  <Icon name={ICON[n.kind]} size={15} />
                </span>
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span className="notif-text">{text(n)}</span>
                  {n.client && <span className="muted small">{n.client}</span>}
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
