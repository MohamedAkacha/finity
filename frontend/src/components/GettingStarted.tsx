import { useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { Icon } from "./Icon";

const KEY = "finity.onboarding.hidden";
const STEPS: Record<string, { title: string; text: string }> = {
  settings: { title: t("Paramétrer le cabinet"), text: t("Logiciel comptable, comptes par défaut, format d'export.") },
  client: { title: t("Créer un client"), text: t("Avec son matricule fiscal, pour distinguer achats et ventes.") },
  upload: { title: t("Importer des pièces"), text: t("Factures, relevés, STEG, tickets : PDF, photo, XML ou Excel.") },
  approve: { title: t("Réviser et approuver"), text: t("Vérifiez les champs marqués * puis approuvez.") },
  export: { title: t("Exporter vers le logiciel"), text: t("Un fichier prêt à importer dans votre logiciel comptable.") },
  security: { title: t("Sécuriser votre compte"), text: t("Activez la double authentification.") },
};

export function GettingStarted() {
  const { data } = useApi<{ steps: { code: string; done: boolean; link: string }[]; done: number; total: number }>(
    "/workflow/onboarding",
  );
  const [hidden, setHidden] = useState(() => {
    try {
      return localStorage.getItem(KEY) === "1";
    } catch {
      return false;
    }
  });
  if (!data || hidden || data.done === data.total) return null;
  const pct = Math.round((data.done / data.total) * 100);
  const next = data.steps.find((s) => !s.done);

  return (
    <div className="card onboarding">
      <div className="row" style={{ marginBottom: 12 }}>
        <div className="safe-icon" style={{ background: "var(--primary)" }}>
          <Icon name="rocket" size={18} />
        </div>
        <div style={{ flex: 1 }}>
          <h2>{t("Bien démarrer avec FINITY")}</h2>
          <div className="muted small">{t("{a} étapes sur {b} terminées", { a: data.done, b: data.total })}</div>
        </div>
        <button
          className="icon-btn"
          title={t("Masquer")}
          onClick={() => {
            try {
              localStorage.setItem(KEY, "1");
            } catch {
              /* private mode */
            }
            setHidden(true);
          }}
        >
          <Icon name="x" size={16} />
        </button>
      </div>
      <div className="progress" style={{ marginBottom: 14 }}>
        <span style={{ width: `${pct}%` }} />
      </div>
      <div className="onboarding-steps">
        {data.steps.map((s, i) => (
          <Link key={s.code} to={s.link} className={`onboarding-step ${s.done ? "done" : ""} ${s === next ? "next" : ""}`}>
            <span className="n">{s.done ? <Icon name="check" size={14} /> : i + 1}</span>
            <span>
              <span className="title">{STEPS[s.code]?.title ?? s.code}</span>
              <span className="muted small">{STEPS[s.code]?.text ?? ""}</span>
            </span>
          </Link>
        ))}
      </div>
    </div>
  );
}
