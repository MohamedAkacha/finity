import { KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, User } from "../api";
import { getLang, setLang, t } from "../i18n";
import { Command, moveSelection, rankCommands } from "../palette";
import { getTheme, toggleTheme } from "../theme";
import { Icon, IconName, fileIcon } from "./Icon";

interface PaletteCommand extends Command {
  icon: IconName;
  run: () => void;
}

interface NavTarget {
  to: string;
  label: string;
  icon: IconName;
}

export const OPEN_PALETTE_EVENT = "finity:palette";

export function openPalette(): void {
  window.dispatchEvent(new Event(OPEN_PALETTE_EVENT));
}

export function CommandPalette({ user, nav }: { user: User; nav: NavTarget[] }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [clients, setClients] = useState<{ id: string; name: string; tax_id: string | null }[]>([]);
  const [docs, setDocs] = useState<{ id: string; filename: string; client_name: string | null }[]>([]);
  const navigate = useNavigate();
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_PALETTE_EVENT, onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_PALETTE_EVENT, onOpen);
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    setQ("");
    setSel(0);
    api
      .get<{ id: string; name: string; tax_id: string | null }[]>("/clients")
      .then(setClients)
      .catch(() => setClients([]));
  }, [open]);

  // Documents are searched on the server, after a short pause in typing.
  useEffect(() => {
    if (!open || q.trim().length < 2) {
      setDocs([]);
      return;
    }
    const timer = setTimeout(() => {
      api
        .get<{ items: { id: string; filename: string; client_name: string | null }[] }>(
          `/documents?q=${encodeURIComponent(q.trim())}&size=6`,
        )
        .then((r) => setDocs(r.items))
        .catch(() => setDocs([]));
    }, 220);
    return () => clearTimeout(timer);
  }, [q, open]);

  const commands = useMemo<PaletteCommand[]>(() => {
    const go = (to: string) => () => navigate(to);
    const list: PaletteCommand[] = nav.map((n) => ({
      id: `nav:${n.to}`,
      group: t("Navigation"),
      label: n.label,
      icon: n.icon,
      run: go(n.to),
    }));
    list.push(
      { id: "act:upload", group: t("Actions"), label: t("Importer des pièces"), icon: "upload", keywords: "upload import", run: go("/upload") },
      { id: "act:review", group: t("Actions"), label: t("Réviser les documents en attente"), icon: "eye", keywords: "review", run: go("/documents?status=to_review") },
      { id: "act:account", group: t("Actions"), label: t("Mon compte"), icon: "users", keywords: "2fa securite mot de passe", run: go("/account") },
      {
        id: "act:theme",
        group: t("Préférences"),
        label: getTheme() === "dark" ? t("Passer en mode clair") : t("Passer en mode sombre"),
        icon: getTheme() === "dark" ? "sun" : "moon",
        keywords: "theme dark light sombre clair",
        run: () => toggleTheme(),
      },
      {
        id: "act:lang",
        group: t("Préférences"),
        label: getLang() === "ar" ? "Passer en français" : "التحويل إلى العربية",
        icon: "globe",
        keywords: "langue language arabe français عربية",
        run: () => setLang(getLang() === "ar" ? "fr" : "ar"),
      },
    );
    if (user.role !== "staff") {
      list.push({ id: "act:export", group: t("Actions"), label: t("Générer un export"), icon: "exports", keywords: "export excel csv", run: go("/exports") });
    }
    for (const c of clients) {
      list.push({
        id: `client:${c.id}`,
        group: t("Clients"),
        label: c.name,
        hint: c.tax_id ?? undefined,
        icon: "clients",
        run: go(`/clients/${c.id}`),
      });
    }
    return list;
  }, [nav, clients, navigate, user.role]);

  const results = useMemo(() => {
    const ranked: PaletteCommand[] = rankCommands(commands, q, q ? 10 : 9);
    const docCmds: PaletteCommand[] = docs.map((d) => ({
      id: `doc:${d.id}`,
      group: t("Documents"),
      label: d.filename,
      hint: d.client_name ?? undefined,
      icon: fileIcon(d.filename),
      run: () => navigate(`/documents/${d.id}`),
    }));
    return [...ranked, ...docCmds];
  }, [commands, docs, q, navigate]);

  useEffect(() => setSel((s) => Math.min(s, Math.max(results.length - 1, 0))), [results.length]);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-idx="${sel}"]`)?.scrollIntoView({ block: "nearest" });
  }, [sel]);

  if (!open) return null;

  function runAt(i: number) {
    const cmd = results[i];
    if (!cmd) return;
    setOpen(false);
    cmd.run();
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSel((s) => moveSelection(s, 1, results.length));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSel((s) => moveSelection(s, -1, results.length));
    } else if (e.key === "Enter") {
      e.preventDefault();
      runAt(sel);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  let lastGroup = "";
  return (
    <div className="palette-backdrop" onMouseDown={() => setOpen(false)}>
      <div className="palette" role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()}>
        <div className="palette-input">
          <Icon name="search" size={18} />
          <input
            autoFocus
            value={q}
            placeholder={t("Rechercher une page, un client, un document…")}
            onChange={(e) => {
              setQ(e.target.value);
              setSel(0);
            }}
            onKeyDown={onKey}
          />
          <span className="kbd">Esc</span>
        </div>
        <div className="palette-list" ref={listRef}>
          {results.length === 0 && <div className="palette-empty">{t("Aucun résultat")}</div>}
          {results.map((r, i) => {
            const header = r.group !== lastGroup ? r.group : null;
            lastGroup = r.group;
            return (
              <div key={r.id}>
                {header && <div className="palette-group">{header}</div>}
                <button
                  data-idx={i}
                  className={`palette-item ${i === sel ? "active" : ""}`}
                  onMouseMove={() => setSel(i)}
                  onClick={() => runAt(i)}
                >
                  <span className="palette-icon">
                    <Icon name={r.icon} size={16} />
                  </span>
                  <span className="palette-label">{r.label}</span>
                  {r.hint && <span className="palette-hint">{r.hint}</span>}
                  {i === sel && <Icon name="corner" size={14} className="palette-enter" />}
                </button>
              </div>
            );
          })}
        </div>
        <div className="palette-foot">
          <span>
            <span className="kbd">↑</span> <span className="kbd">↓</span> {t("naviguer")}
          </span>
          <span>
            <span className="kbd">↵</span> {t("ouvrir")}
          </span>
          <span className="spacer" />
          <span className="palette-brand">FINITY AI</span>
        </div>
      </div>
    </div>
  );
}
