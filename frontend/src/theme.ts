// Light / dark theme, remembered per browser. Applied as <html data-theme="...">.
export type Theme = "light" | "dark";
const KEY = "finity.theme";

export function initialTheme(stored: string | null, prefersDark: boolean): Theme {
  if (stored === "light" || stored === "dark") return stored;
  return prefersDark ? "dark" : "light";
}

function read(): Theme {
  try {
    const prefersDark = typeof matchMedia !== "undefined" && matchMedia("(prefers-color-scheme: dark)").matches;
    return initialTheme(typeof localStorage !== "undefined" ? localStorage.getItem(KEY) : null, prefersDark);
  } catch {
    return "light";
  }
}

let current: Theme = read();

export function getTheme(): Theme {
  return current;
}

export function applyTheme(theme: Theme = current): void {
  current = theme;
  document.documentElement.dataset.theme = theme;
}

export function setTheme(theme: Theme): void {
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    /* private mode */
  }
  applyTheme(theme);
  window.dispatchEvent(new CustomEvent("finity:theme", { detail: theme }));
}

export function toggleTheme(): Theme {
  const next: Theme = current === "dark" ? "light" : "dark";
  setTheme(next);
  return next;
}
