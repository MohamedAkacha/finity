import { t, tm } from "./i18n";
const BASE = "/api/v1";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: "admin" | "accountant" | "staff";
  totp_enabled?: boolean;
  office: { id: string; name: string };
}

const store = {
  get access() {
    return localStorage.getItem("finity.access");
  },
  get refresh() {
    return localStorage.getItem("finity.refresh");
  },
  set(access: string, refresh: string) {
    localStorage.setItem("finity.access", access);
    localStorage.setItem("finity.refresh", refresh);
  },
  clear() {
    localStorage.removeItem("finity.access");
    localStorage.removeItem("finity.refresh");
    localStorage.removeItem("finity.user");
  },
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail?: unknown,
  ) {
    super(message);
  }
}

let refreshing: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  if (!store.refresh) return false;
  refreshing ??= fetch(`${BASE}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: store.refresh }),
  })
    .then(async (r) => {
      if (!r.ok) return false;
      const data = await r.json();
      store.set(data.access_token, data.refresh_token);
      localStorage.setItem("finity.user", JSON.stringify(data.user));
      return true;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

async function request(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  if (store.access) headers.set("Authorization", `Bearer ${store.access}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (res.status === 401 && retry && (await tryRefresh())) return request(path, init, false);
  if (res.status === 401) {
    store.clear();
    if (!location.pathname.startsWith("/login")) location.href = "/login";
  }
  if (!res.ok) {
    let detail: unknown = null;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* not JSON */
    }
    const message =
      typeof detail === "string"
        ? detail
        : (detail as { message?: string })?.message ?? (Array.isArray(detail) ? t("Données invalides") : t("Erreur {status}", { status: res.status }));
    throw new ApiError(res.status, message, detail);
  }
  return res;
}

async function anonymousPost(path: string, body: unknown) {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, tm(data.detail ?? t("Connexion impossible")));
  return data;
}

function signIn(data: { access_token: string; refresh_token: string; user: User }): User {
  store.set(data.access_token, data.refresh_token);
  localStorage.setItem("finity.user", JSON.stringify(data.user));
  return data.user;
}

export const api = {
  get: async <T>(path: string): Promise<T> => (await request(path)).json(),
  post: async <T>(path: string, body?: unknown): Promise<T> =>
    (await request(path, { method: "POST", body: body instanceof FormData ? body : JSON.stringify(body ?? {}) })).json(),
  patch: async <T>(path: string, body: unknown): Promise<T> =>
    (await request(path, { method: "PATCH", body: JSON.stringify(body) })).json(),
  put: async <T>(path: string, body: unknown): Promise<T> =>
    (await request(path, { method: "PUT", body: JSON.stringify(body) })).json(),
  del: async <T>(path: string): Promise<T> => (await request(path, { method: "DELETE" })).json(),
  blob: async (path: string): Promise<Blob> => (await request(path)).blob(),

  /** Returns the user, or {mfaToken} when the account has two-factor authentication. */
  async login(email: string, password: string): Promise<User | { mfaToken: string }> {
    const data = await anonymousPost("/auth/login", { email, password });
    if (data.mfa_required) return { mfaToken: data.mfa_token as string };
    return signIn(data);
  },
  async loginMfa(mfaToken: string, code: string): Promise<User> {
    return signIn(await anonymousPost("/auth/mfa", { mfa_token: mfaToken, code }));
  },
  logout() {
    store.clear();
    location.href = "/login";
  },
  currentUser(): User | null {
    const raw = localStorage.getItem("finity.user");
    return raw && store.access ? (JSON.parse(raw) as User) : null;
  },
};

export async function download(path: string, filename: string) {
  const blob = await api.blob(path);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
