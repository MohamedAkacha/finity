import { FormEvent, useEffect, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { api, User } from "./api";
import { Icon, IconName } from "./components/Icon";
import { Avatar } from "./components/ui";
import { ROLE_LABELS } from "./format";
import { REFRESH_EVENT } from "./events";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Clients from "./pages/Clients";
import ClientDetail from "./pages/ClientDetail";
import Upload from "./pages/Upload";
import Documents from "./pages/Documents";
import Review from "./pages/Review";
import Exports from "./pages/Exports";
import Credits from "./pages/Credits";
import Users from "./pages/Users";
import Settings from "./pages/Settings";
import Audit from "./pages/Audit";
import Reconciliation from "./pages/Reconciliation";
import Account from "./pages/Account";
import Checklist from "./pages/Checklist";
import Reports from "./pages/Reports";
import Inbox from "./pages/Inbox";
import Quality from "./pages/Quality";
import Tax from "./pages/Tax";
import Tasks from "./pages/Tasks";
import Fees from "./pages/Fees";
import { Notifications } from "./components/Notifications";
import { OPEN_SHORTCUTS_EVENT, ShortcutsHelp } from "./components/ShortcutsHelp";
import { CommandPalette, openPalette } from "./components/CommandPalette";
import { getLang, setLang, t } from "./i18n";
import { getTheme, Theme, toggleTheme } from "./theme";

type Role = User["role"];
interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  roles: Role[];
  badge?: "review" | "inbox";
  feature?: "tax" | "fees"; // hidden when the plan does not include it (Starter)
}

const ALL: Role[] = ["admin", "accountant", "staff"];
const MANAGERS: Role[] = ["admin", "accountant"];
const ADMIN: Role[] = ["admin"];

const SECTIONS: { title: string; items: NavItem[] }[] = [
  {
    title: t("Travail"),
    items: [
      { to: "/", label: t("Tableau de bord"), icon: "dashboard", roles: ALL },
      { to: "/upload", label: t("Importer"), icon: "upload", roles: ALL },
      { to: "/inbox", label: t("Boîte de réception"), icon: "inbox", roles: ALL, badge: "inbox" },
      { to: "/documents", label: t("Documents"), icon: "documents", roles: ALL, badge: "review" },
      { to: "/reconciliation", label: t("Rapprochement"), icon: "link", roles: ALL },
      { to: "/checklist", label: t("Suivi des pièces"), icon: "checklist", roles: ALL },
      { to: "/clients", label: t("Clients"), icon: "clients", roles: ALL },
      { to: "/reports", label: t("Rapports"), icon: "chart", roles: ALL },
      { to: "/tax", label: t("Fiscalité"), icon: "calendar", roles: ALL, feature: "tax" },
      { to: "/tasks", label: t("Tâches"), icon: "task", roles: ALL },
      { to: "/exports", label: t("Exports"), icon: "exports", roles: MANAGERS },
    ],
  },
  {
    title: t("Cabinet"),
    items: [
      { to: "/fees", label: t("Honoraires"), icon: "wallet", roles: ADMIN, feature: "fees" },
      { to: "/quality", label: t("Qualité de l'IA"), icon: "sparkles", roles: MANAGERS },
      { to: "/credits", label: t("Abonnement"), icon: "credits", roles: ADMIN },
      { to: "/users", label: t("Utilisateurs"), icon: "users", roles: ADMIN },
      { to: "/settings", label: t("Paramètres"), icon: "settings", roles: ADMIN },
      { to: "/audit", label: t("Journal d'audit"), icon: "audit", roles: ADMIN },
    ],
  },
];

function Guard({ user, roles, children }: { user: User; roles?: Role[]; children: JSX.Element }) {
  if (roles && !roles.includes(user.role)) return <Navigate to="/" replace />;
  return children;
}

function useShellCounters() {
  const [toReview, setToReview] = useState<number | null>(null);
  const [balance, setBalance] = useState<number | null>(null);
  const [credit, setCredit] = useState<{ low: boolean; status: string; without: string[] }>({ low: false, status: "trial", without: [] });
  const [inbox, setInbox] = useState<number | null>(null);
  const location = useLocation();
  useEffect(() => {
    let alive = true;
    const load = () => {
      api
        .get<{ total: number }>("/documents?status=to_review&size=1")
        .then((r) => alive && setToReview(r.total))
        .catch(() => undefined);
      api
        .get<unknown[]>("/inbox?status=unassigned")
        .then((r) => alive && setInbox(r.length))
        .catch(() => undefined);
      api
        .get<{ balance: number; low: boolean; status: string; subscription: { without?: string[] } | null }>("/credits/balance")
        .then((r) => {
          if (!alive) return;
          setBalance(r.balance);
          setCredit({ low: r.low, status: r.status, without: r.subscription?.without ?? [] });
        })
        .catch(() => undefined);
    };
    load();
    const timer = setInterval(load, 30000);
    window.addEventListener(REFRESH_EVENT, load);
    return () => {
      alive = false;
      clearInterval(timer);
      window.removeEventListener(REFRESH_EVENT, load);
    };
  }, [location.pathname]);
  return { toReview, balance, inbox, credit };
}

function Shell({ user }: { user: User }) {
  const { toReview, balance, inbox, credit } = useShellCounters();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [theme, setThemeState] = useState<Theme>(getTheme());
  const lang = getLang();
  const visible = (n: NavItem) => n.roles.includes(user.role) && !(n.feature && credit.without.includes(n.feature));
  const navTargets = SECTIONS.flatMap((s) => s.items).filter(visible);

  function search(e: FormEvent) {
    e.preventDefault();
    navigate(q.trim() ? `/documents?q=${encodeURIComponent(q.trim())}` : "/documents");
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="logo">F</div>
          <div>
            <div className="brand-name">
              FINITY <span>AI</span>
            </div>
            <div className="brand-tag">{t("Smart Compta, Zero Hassle")}</div>
          </div>
        </div>
        <div className="office-chip">
          <Icon name="clients" size={16} />
          <span>{user.office.name}</span>
        </div>
        {SECTIONS.map((s) => {
          const items = s.items.filter(visible);
          if (!items.length) return null;
          return (
            <div key={s.title}>
              <div className="nav-section">{s.title}</div>
              <nav>
                {items.map((n) => (
                  <NavLink key={n.to} to={n.to} end={n.to === "/"}>
                    <Icon name={n.icon} size={18} />
                    {n.label}
                    {n.badge === "review" && !!toReview && <span className="nav-badge">{toReview}</span>}
                    {n.badge === "inbox" && !!inbox && <span className="nav-badge">{inbox}</span>}
                  </NavLink>
                ))}
              </nav>
            </div>
          );
        })}
        <div className="sidebar-foot">
          <Avatar name={user.full_name} size={34} />
          <div className="who" role="link" title={t("Mon compte")} onClick={() => navigate("/account")}>
            <div>{user.full_name}</div>
            <div>{ROLE_LABELS[user.role]}</div>
          </div>
          <button className="icon-btn" title={t("Se déconnecter")} onClick={() => api.logout()}>
            <Icon name="logout" size={17} />
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <form className="search" onSubmit={search}>
            <Icon name="search" size={16} />
            <input placeholder={t("Rechercher un document…")} value={q} onChange={(e) => setQ(e.target.value)} />
          </form>
          <button type="button" className="cmdk-btn" onClick={openPalette} title={t("Recherche rapide")}>
            <Icon name="command" size={14} />
            <span>{t("Commandes")}</span>
            <span className="kbd">Ctrl K</span>
          </button>
          <div className="spacer" />
          <div className="seg" role="group" aria-label={t("Langue")}>
            <button type="button" className={lang === "fr" ? "on" : ""} onClick={() => lang !== "fr" && setLang("fr")}>
              FR
            </button>
            <button type="button" className={lang === "ar" ? "on" : ""} onClick={() => lang !== "ar" && setLang("ar")}>
              عربي
            </button>
          </div>
          <Notifications />
          <button
            type="button"
            className="icon-btn theme-btn"
            title={t("Raccourcis clavier")}
            onClick={() => window.dispatchEvent(new Event(OPEN_SHORTCUTS_EVENT))}
          >
            <Icon name="help" size={17} />
          </button>
          <button
            type="button"
            className="icon-btn theme-btn"
            title={theme === "dark" ? t("Mode clair") : t("Mode sombre")}
            onClick={() => setThemeState(toggleTheme())}
          >
            <Icon name={theme === "dark" ? "sun" : "moon"} size={17} />
          </button>
          {balance !== null && (
            <Link to={user.role === "admin" ? "/credits" : "/"} className={`credit-pill ${credit.low ? "low" : ""}`}>
              <Icon name="credits" size={15} /> {t("{n} crédits", { n: balance })}
            </Link>
          )}
          <Link to="/upload" className="btn primary">
            <Icon name="upload" size={16} /> {t("Importer")}
          </Link>
        </header>

        <main className="content">
          {credit.status === "expired" && (
            <div className="expired-banner">
              <Icon name="lock" size={16} />
              <span>{t("Abonnement expiré : consultation et export uniquement. Renouvelez pour importer et traiter de nouvelles pièces.")}</span>
              {user.role === "admin" && (
                <Link to="/credits" className="btn sm">
                  {t("Voir l'abonnement")}
                </Link>
              )}
            </div>
          )}
          <Routes>
            <Route path="/login" element={<Navigate to="/" replace />} />
            <Route path="/" element={<Dashboard user={user} />} />
            <Route path="/clients" element={<Clients user={user} />} />
            <Route path="/clients/:id" element={<ClientDetail user={user} />} />
            <Route path="/upload" element={<Upload />} />
            <Route path="/documents" element={<Documents user={user} />} />
            <Route path="/documents/:id" element={<Review user={user} />} />
            <Route path="/reconciliation" element={<Reconciliation user={user} />} />
            <Route path="/account" element={<Account />} />
            <Route path="/checklist" element={<Checklist user={user} />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/inbox" element={<Inbox user={user} />} />
            <Route path="/tax" element={<Tax user={user} />} />
            <Route path="/tasks" element={<Tasks user={user} />} />
            <Route
              path="/fees"
              element={
                <Guard user={user} roles={ADMIN}>
                  <Fees />
                </Guard>
              }
            />
            <Route path="/quality" element={<Guard user={user} roles={MANAGERS}><Quality /></Guard>} />
            <Route path="/exports" element={<Guard user={user} roles={MANAGERS}><Exports /></Guard>} />
            <Route path="/credits" element={<Guard user={user} roles={ADMIN}><Credits /></Guard>} />
            <Route path="/users" element={<Guard user={user} roles={ADMIN}><Users user={user} /></Guard>} />
            <Route path="/settings" element={<Guard user={user} roles={ADMIN}><Settings /></Guard>} />
            <Route path="/audit" element={<Guard user={user} roles={ADMIN}><Audit /></Guard>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
      <CommandPalette user={user} nav={navTargets} />
      <ShortcutsHelp />
    </div>
  );
}

export default function App() {
  const user = api.currentUser();
  if (!user) {
    return (
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }
  return <Shell user={user} />;
}
