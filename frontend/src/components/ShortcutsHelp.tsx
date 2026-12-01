import { useEffect, useState } from "react";
import { t } from "../i18n";
import { Modal } from "./ui";

export const OPEN_SHORTCUTS_EVENT = "finity:shortcuts";

const SHORTCUTS: [string, string][] = [
  ["Ctrl K", t("Recherche rapide et commandes")],
  ["?", t("Afficher cette aide")],
  ["Ctrl ↵", t("Approuver et passer au suivant (révision)")],
  ["Alt N", t("Document suivant sans approuver")],
  ["Ctrl S", t("Enregistrer les corrections")],
  ["Esc", t("Fermer une fenêtre")],
];

export function ShortcutsHelp() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
      if (e.key === "?" && !typing && !e.ctrlKey && !e.metaKey) setOpen((o) => !o);
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_SHORTCUTS_EVENT, onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_SHORTCUTS_EVENT, onOpen);
    };
  }, []);
  return (
    <Modal open={open} title={t("Raccourcis clavier")} onClose={() => setOpen(false)}>
      <div className="shortcuts">
        {SHORTCUTS.map(([keys, label]) => (
          <div key={keys} className="shortcut">
            <span>{label}</span>
            <span className="row" style={{ gap: 4 }}>
              {keys.split(" ").map((k) => (
                <span key={k} className="kbd">
                  {k}
                </span>
              ))}
            </span>
          </div>
        ))}
      </div>
    </Modal>
  );
}
