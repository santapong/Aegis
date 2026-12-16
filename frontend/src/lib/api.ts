import { useAuthStore } from "@/stores/auth-store";
import { useToastStore } from "@/stores/toast-store";
import type {
  AIRecommendation,
  NotificationListResponse,
  Notification,
  Transaction,
  SymbolSearchResponse,
  QuoteResponse,
  MarketStatus,
  Budget,
  BudgetTemplate,
} from "@/types";
import type {
  CapabilitiesResponse,
  MoneyViewConfig,
  MoneyViewResponse,
  MoneyViewSummary,
  MoneyViewValidateResponse,
  RenderedViewResponse,
  ViewPresetResponse,
} from "@/types/money-view";

// Same-origin by default — the browser hits `/api/*` and Next.js
// rewrites (server-side) to BACKEND_INTERNAL_URL. Override with
// NEXT_PUBLIC_API_URL only if you intentionally want the browser to
// reach the backend directly (e.g. to bypass Vercel's response buffering
// for streaming AI responses). Empty string falls through to relative
// `/api/...` URLs which the rewrite handles.
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";

export class APIError extends Error {
  status: number;
  detail?: string;
  code?: string;

  constructor(status: number, message: string, detail?: string, code?: string) {
    super(message);
    this.name = "APIError";
    this.status = status;
    this.detail = detail;
    this.code = code;
  }
}

const PUBLIC_ENDPOINTS = ["/api/auth/login", "/api/auth/register"];

// Dedupe the session-expired toast: when a token expires, multiple in-flight
// requests fire 401 at once. Only surface one user-facing toast per minute.
let lastSessionExpiredToastAt = 0;

function notifySessionExpired() {
  const now = Date.now();
  if (now - lastSessionExpiredToastAt < 60_000) return;
  lastSessionExpiredToastAt = now;
  try {
    useToastStore.getState().addToast({
      type: "warning",
      message: "Your session expired",
      description: "Please sign in again to continue.",
    });
  } catch {
    // Toast store not initialised yet — drop quietly.
  }
}

async function fetchJSON<T>(url: string, init?: RequestInit): Promise<T> {
  const isPublic = PUBLIC_ENDPOINTS.some((p) => url.startsWith(p));
  const origin = useAuthStore.getState();
  const sessionChanged = () => {
    const current = useAuthStore.getState();
    return (
      current.user !== origin.user ||
      current.token !== origin.token ||
      current.isAuthenticated !== origin.isAuthenticated
    );
  };
  const checkSession = () => {
    if (!isPublic && sessionChanged()) {
      throw new APIError(
        409,
        "Session changed",
        "Your sign-in changed while this request was running. Review the current workspace and retry.",
      );
    }
  };
  // Auth is now cookie-based — the backend sets an httpOnly cookie on
  // login that the browser auto-attaches when `credentials: 'include'`
  // is set. For backward-compat with users mid-migration, if a token
  // is still in the store we also send it as a Bearer header; the
  // backend prefers the cookie when both are present.
  const legacyToken = isPublic ? null : useAuthStore.getState().token;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(legacyToken ? { Authorization: `Bearer ${legacyToken}` } : {}),
  };
  const res = await fetch(`${API_BASE}${url}`, {
    headers,
    credentials: "include",
    ...init,
  });
  checkSession();
  if (res.status === 401) {
    if (isPublic) {
      let detail: string | undefined;
      try {
        const body = await res.json();
        detail = body.detail || body.message;
      } catch {}
      throw new APIError(401, "Invalid credentials", detail);
    }
    notifySessionExpired();
    useAuthStore.getState().logout();
    throw new APIError(401, "Session expired");
  }
  if (!res.ok) {
    let detail: string | undefined;
    let errorCode: string | undefined;
    try {
      const body = await res.json();
      const raw = body.detail || body.message;
      if (typeof raw === "string") {
        detail = raw;
      } else if (Array.isArray(raw)) {
        detail = raw
          .slice(0, 5)
          .map((issue: { loc?: (string | number)[]; msg?: string }) => {
            const field =
              issue.loc?.filter((part) => part !== "body").join(" ") || "Field";
            return `${field}: ${issue.msg || "Check this value"}`;
          })
          .join(". ");
      } else if (raw && typeof raw === "object") {
        const obj = raw as {
          error?: unknown;
          message?: unknown;
          errors?: Array<{ loc?: unknown; message?: unknown }>;
        };
        if (typeof obj.error === "string") {
          errorCode = obj.error;
        }
        if (Array.isArray(obj.errors) && obj.errors.length > 0) {
          detail = obj.errors
            .slice(0, 5)
            .map((e) => `${String(e.loc ?? "config")}: ${String(e.message ?? "Invalid value")}`)
            .join(". ");
        } else if (typeof obj.message === "string") {
          detail = obj.message;
        }
      }
    } catch {}
    throw new APIError(res.status, `API error: ${res.status}`, detail, errorCode);
  }
  if (res.status === 204) return undefined as T;
  const result = await res.json();
  checkSession();
  return result;
}

/** DELETE helper that runs through fetchJSON's auth + error pipeline. */
function fetchDELETE(path: string): Promise<void> {
  return fetchJSON<void>(path, { method: "DELETE" });
}

interface AuthUser {
  id: string;
  email: string;
  username: string;
  is_active: boolean;
  onboarded_at: string | null;
  created_at: string;
}

export const authAPI = {
  register: (data: { email: string; username: string; password: string }) =>
    fetchJSON<AuthUser>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  login: (data: { email: string; password: string }) =>
    fetchJSON<{ access_token: string; token_type: string }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  /**
   * Exchange a Google Identity Services credential (ID token) for an
   * Aegis JWT. Backend verifies the credential's signature against
   * Google's public certs, then either signs in the matched user or
   * creates a new account (auto-linking by email when applicable).
   */
  googleSignIn: (credential: string) =>
    fetchJSON<{ access_token: string; token_type: string }>(
      "/api/auth/google",
      { method: "POST", body: JSON.stringify({ credential }) },
    ),
  me: () => fetchJSON<AuthUser>("/api/auth/me"),
  /** Clear the httpOnly session cookie server-side. The client store
   *  is wiped separately by useAuthStore.logout(). */
  logout: () => fetchJSON<void>("/api/auth/logout", { method: "POST" }),
  markOnboarded: () =>
    fetchJSON<AuthUser>("/api/auth/onboarded", { method: "POST" }),
};

export const dashboardAPI = {
  /**
   * One round-trip for the dashboard page — replaces 6 separate
   * useQuery calls (summary + charts + health-score + cashflow +
   * anomalies + AI summaries). Backed by its own cache scope
   * `dashboard:bundle` that's invalidated on every transaction /
   * plan / budget mutation.
   */
  bundle: () => fetchJSON("/api/dashboard/bundle"),
  // Single-scope endpoints kept for direct callers (CLI, mobile,
  // pages that only need one slice). The frontend dashboard page
  // uses `bundle` exclusively.
  summary: () => fetchJSON("/api/dashboard/summary"),
  charts: () => fetchJSON("/api/dashboard/charts"),
  healthScore: () => fetchJSON("/api/dashboard/health-score"),
  cashflowForecast: (months = 6) =>
    fetchJSON(`/api/dashboard/cashflow-forecast?months=${months}`),
};

export const transactionsAPI = {
  list: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params).toString() : "";
    return fetchJSON<Transaction[]>(`/api/transactions/${qs}`);
  },
  search: (q: string, limit = 20) =>
    fetchJSON<Transaction[]>(
      `/api/transactions/?q=${encodeURIComponent(q)}&limit=${limit}`,
    ),
  create: (data: Record<string, unknown>) =>
    fetchJSON("/api/transactions/", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  update: (id: string, data: Record<string, unknown>) =>
    fetchJSON(`/api/transactions/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  summary: (start?: string, end?: string) => {
    const params = new URLSearchParams();
    if (start) params.set("start_date", start);
    if (end) params.set("end_date", end);
    return fetchJSON(`/api/transactions/summary?${params}`);
  },
  anomalies: (days = 90, threshold = 2.0) =>
    fetchJSON(
      `/api/transactions/anomalies?days=${days}&threshold=${threshold}`,
    ),
  recurring: () => fetchJSON("/api/transactions/recurring"),
  upcoming: (days = 30) => fetchJSON(`/api/transactions/upcoming?days=${days}`),
  delete: (id: string) => fetchDELETE(`/api/transactions/${id}`),
  importPreview: async (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    const legacyToken = useAuthStore.getState().token;
    const res = await fetch(`${API_BASE}/api/transactions/import/preview`, {
      method: "POST",
      body: formData,
      // Cookie auth — must opt in per-request when bypassing fetchJSON.
      // Legacy bearer header kept for users mid-migration (pre-cookie
      // session still has a token in memory).
      credentials: "include",
      headers: legacyToken ? { Authorization: `Bearer ${legacyToken}` } : {},
    });
    if (!res.ok) throw new APIError(res.status, "Import preview failed");
    return res.json();
  },
  importConfirm: (rows: unknown[]) =>
    fetchJSON("/api/transactions/import/confirm", {
      method: "POST",
      body: JSON.stringify({ rows }),
    }),
};

export const tagsAPI = {
  list: () => fetchJSON("/api/tags/"),
  create: (data: { name: string; color: string }) =>
    fetchJSON("/api/tags/", { method: "POST", body: JSON.stringify(data) }),
  update: (id: string, data: { name?: string; color?: string }) =>
    fetchJSON(`/api/tags/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  delete: (id: string) => fetchDELETE(`/api/tags/${id}`),
};

export const plansAPI = {
  list: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params).toString() : "";
    return fetchJSON(`/api/plans/${qs}`);
  },
  get: (id: string) => fetchJSON(`/api/plans/${id}`),
  create: (data: Record<string, unknown>) =>
    fetchJSON("/api/plans/", { method: "POST", body: JSON.stringify(data) }),
  update: (id: string, data: Record<string, unknown>) =>
    fetchJSON(`/api/plans/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  updateProgress: (id: string, progress: number) =>
    fetchJSON(`/api/plans/${id}/progress`, {
      method: "PATCH",
      body: JSON.stringify({ progress }),
    }),
  delete: (id: string) => fetchDELETE(`/api/plans/${id}`),
};

export const budgetsAPI = {
  list: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params).toString() : "";
    return fetchJSON(`/api/budgets/${qs}`);
  },
  create: (data: Record<string, unknown>) =>
    fetchJSON("/api/budgets/", { method: "POST", body: JSON.stringify(data) }),
  update: (id: string, data: Record<string, unknown>) =>
    fetchJSON(`/api/budgets/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  delete: (id: string) => fetchDELETE(`/api/budgets/${id}`),
  comparison: (start?: string, end?: string) => {
    const params = new URLSearchParams();
    if (start) params.set("period_start", start);
    if (end) params.set("period_end", end);
    return fetchJSON(`/api/budgets/comparison?${params}`);
  },
  listTemplates: () =>
    fetchJSON<{ templates: BudgetTemplate[] }>("/api/budgets/templates"),
  /** Adopt a template: creates one budget per category for the current
   *  month, sized by monthly income. Idempotent server-side. */
  adoptTemplate: (key: string, monthlyIncome: number) =>
    fetchJSON<Budget[]>(`/api/budgets/templates/${key}/adopt`, {
      method: "POST",
      body: JSON.stringify({ monthly_income: monthlyIncome }),
    }),
};

export const tripsAPI = {
  list: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params).toString() : "";
    return fetchJSON(`/api/trips/${qs}`);
  },
  get: (id: string) => fetchJSON(`/api/trips/${id}`),
  create: (data: Record<string, unknown>) =>
    fetchJSON("/api/trips/", { method: "POST", body: JSON.stringify(data) }),
  update: (id: string, data: Record<string, unknown>) =>
    fetchJSON(`/api/trips/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  delete: (id: string) => fetchDELETE(`/api/trips/${id}`),
  summary: (id: string) => fetchJSON(`/api/trips/${id}/summary`),
};

export const calendarAPI = {
  events: (start: string, end: string) =>
    fetchJSON(`/api/calendar/events?start=${start}&end=${end}`),
  moveEvent: (
    id: string,
    data: { new_start: string; new_end?: string | null },
  ) => {
    const params = new URLSearchParams();
    params.set("new_start", data.new_start);
    if (data.new_end) params.set("new_end", data.new_end);
    return fetchJSON(`/api/calendar/events/${id}/move?${params.toString()}`, {
      method: "PUT",
    });
  },
};

export const ganttAPI = {
  tasks: () => fetchJSON("/api/gantt/tasks"),
  update: (
    id: string,
    data: { start?: string; end?: string; progress?: number },
  ) => {
    const params = new URLSearchParams();
    if (data.start) params.set("start", data.start);
    if (data.end) params.set("end", data.end);
    if (data.progress !== undefined)
      params.set("progress", String(data.progress));
    return fetchJSON(`/api/gantt/tasks/${id}?${params.toString()}`, {
      method: "PUT",
    });
  },
};

/**
 * Wire shape for GET /api/ai/models — what the settings picker renders.
 *
 * `stale: true` means the provider's model list could not be fetched and
 * `models` is just `current` echoed back; the UI should say so rather than
 * present a one-item dropdown as if it were the full catalog.
 */
export interface AIModelsPayload {
  provider: string;
  /** The model actually in effect: the override if set, else `default`. */
  current: string;
  /** The server's env default — what clearing the override falls back to. */
  default: string;
  /** null when no override is stored. */
  override: string | null;
  models: string[];
  stale: boolean;
  error: string | null;
  base_url?: string | null;
  configured?: boolean;
  supported_providers?: string[];
}

export interface AIForecastPayload {
  projected_balance: number;
  projected_income: number;
  projected_expenses: number;
  months_ahead: number;
  insights: string[];
  provider?: string | null;
  model?: string | null;
}

export interface AgentChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface AgentToolTrace {
  tool: string;
  arguments: Record<string, unknown>;
  summary: string;
}

export interface AgentProposedAction {
  id: string;
  action_type: "create_view" | "create_budget" | "create_goal" | "create_plan";
  title: string;
  summary: string;
  payload: Record<string, unknown>;
}

export interface AgentChatResponse {
  reply: string;
  provider: string;
  model: string;
  tool_traces: AgentToolTrace[];
  proposed_actions: AgentProposedAction[];
  warnings: string[];
}

export interface AgentApplyActionResponse {
  status: "applied";
  action_type: string;
  resource_id: string;
  title: string;
  slug?: string | null;
  link: string;
}

/** Wire shape for GET /api/ai/usage. */
export interface AIUsageModelRow {
  model: string;
  provider: string;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  /** null when neither the provider nor the static table prices this model. */
  estimated_cost_usd: number | null;
  /** "provider" (live) or "table" (static, see prices_as_of). */
  cost_source: string | null;
}

export interface AIUsagePayload {
  period_days: number;
  total_calls: number;
  total_input_tokens: number;
  total_output_tokens: number;
  /** Sum over priced rows only; null when nothing could be priced. */
  estimated_cost_usd: number | null;
  /** Models excluded from the total because no price was available. */
  models_missing_price: string[];
  prices_as_of: string;
  by_model: AIUsageModelRow[];
}

export interface AIRequestOverrides {
  provider?: string;
  model?: string;
  base_url?: string;
}

export const aiAPI = {
  models: (provider?: string, baseUrl?: string) => {
    const params = new URLSearchParams();
    if (provider) params.set("provider", provider);
    if (baseUrl) params.set("base_url", baseUrl);
    const qs = params.toString();
    return fetchJSON<AIModelsPayload>(`/api/ai/models${qs ? `?${qs}` : ""}`);
  },
  usage: (days = 30) => fetchJSON<AIUsagePayload>(`/api/ai/usage?days=${days}`),
  analyze: (
    question?: string,
    opts?: AIRequestOverrides & { date_range_days?: number },
  ) =>
    fetchJSON<AIRecommendation[]>("/api/ai/analyze", {
      method: "POST",
      body: JSON.stringify({
        ...(question !== undefined ? { question } : {}),
        ...(opts?.date_range_days !== undefined
          ? { date_range_days: opts.date_range_days }
          : {}),
        ...(opts?.provider ? { provider: opts.provider } : {}),
        ...(opts?.model ? { model: opts.model } : {}),
        ...(opts?.base_url ? { base_url: opts.base_url } : {}),
      }),
    }),
  forecast: (months = 3, opts?: AIRequestOverrides) =>
    fetchJSON<AIForecastPayload>("/api/ai/forecast", {
      method: "POST",
      body: JSON.stringify({
        months_ahead: months,
        ...(opts?.provider ? { provider: opts.provider } : {}),
        ...(opts?.model ? { model: opts.model } : {}),
        ...(opts?.base_url ? { base_url: opts.base_url } : {}),
      }),
    }),
  history: () => fetchJSON<AIRecommendation[]>("/api/ai/history"),
  accept: (id: string) =>
    fetchJSON<{ status: string }>(
      `/api/ai/history/${encodeURIComponent(id)}/accept`,
      { method: "PATCH" },
    ),
  dismiss: (id: string) =>
    fetchDELETE(`/api/ai/history/${encodeURIComponent(id)}`),
  chat: (payload: {
    messages: AgentChatMessage[];
    provider?: string;
    model?: string;
    base_url?: string;
    active_view_slug?: string;
  }) =>
    fetchJSON<AgentChatResponse>("/api/ai/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  applyAction: (
    action_type: AgentProposedAction["action_type"],
    payload: Record<string, unknown>,
  ) =>
    fetchJSON<AgentApplyActionResponse>("/api/ai/agent/apply", {
      method: "POST",
      body: JSON.stringify({ action_type, payload }),
    }),
  weeklySummary: () => fetchJSON("/api/ai/weekly-summary"),
  insights: () => fetchJSON("/api/ai/insights"),
  generateView: (
    input:
      | string
      | {
          prompt: string;
          current_config?: Record<string, unknown> | null;
          current_title?: string | null;
          provider?: string;
          model?: string;
          base_url?: string;
        },
  ) =>
    fetchJSON<{
      title: string;
      description?: string | null;
      config: MoneyViewConfig;
      yaml: string;
      provider?: string | null;
      model?: string | null;
    }>("/api/ai/generate-view", {
      method: "POST",
      body: JSON.stringify(
        typeof input === "string" ? { prompt: input } : input,
      ),
    }),
};

export const reportsAPI = {
  categoryComparison: (months = 6) =>
    fetchJSON(`/api/reports/category-comparison?months=${months}`),
  /**
   * Download the CSV export through an authenticated fetch, then trigger a
   * client-side `&lt;a download&gt;` click. Mirrors `exportPDF` so a token-less
   * `window.open` doesn't 401 in a popup.
   */
  exportCSV: async (start?: string, end?: string) => {
    const params = new URLSearchParams();
    if (start) params.set("start_date", start);
    if (end) params.set("end_date", end);
    const legacyToken = useAuthStore.getState().token;
    const res = await fetch(`${API_BASE}/api/reports/export?${params}`, {
      // Cookie auth — send the httpOnly session cookie. Legacy bearer
      // header included for users still on a pre-cookie session.
      credentials: "include",
      headers: legacyToken ? { Authorization: `Bearer ${legacyToken}` } : {},
    });
    if (!res.ok) throw new APIError(res.status, "CSV export failed");
    const blob = await res.blob();
    const filename =
      res.headers
        .get("Content-Disposition")
        ?.match(/filename="([^"]+)"/)?.[1] || "aegis-transactions.csv";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
  exportPDF: async (start?: string, end?: string) => {
    const params = new URLSearchParams();
    if (start) params.set("start_date", start);
    if (end) params.set("end_date", end);
    const legacyToken = useAuthStore.getState().token;
    const res = await fetch(`${API_BASE}/api/reports/export.pdf?${params}`, {
      credentials: "include",
      headers: legacyToken ? { Authorization: `Bearer ${legacyToken}` } : {},
    });
    if (!res.ok) throw new APIError(res.status, "PDF export failed");
    const blob = await res.blob();
    const filename =
      res.headers
        .get("Content-Disposition")
        ?.match(/filename="([^"]+)"/)?.[1] || "aegis-report.pdf";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
  /**
   * Background PDF export — enqueues the render on the worker queue,
   * polls for completion, then downloads. Use this when the synchronous
   * `exportPDF` would block the worker for too long (large date range,
   * heavy traffic). Falls back to the inline endpoint when the queue
   * isn't configured (backend returns the PDF directly).
   *
   * Signature mirrors `exportPDF` so call sites can swap by flipping
   * one identifier.
   */
  exportPDFAsync: async (start?: string, end?: string) => {
    const params = new URLSearchParams();
    if (start) params.set("start_date", start);
    if (end) params.set("end_date", end);
    params.set("background", "true");

    const enqueueRes = await fetchJSON<
      | {
          job_id: string;
          status: string;
          poll_url: string;
          download_url: string;
        }
      | Blob
    >(`/api/reports/export.pdf?${params}`);

    // If the backend fell back to inline rendering (Redis not
    // configured) it returns the PDF bytes directly. fetchJSON would
    // have failed to JSON-parse those, so the legacy path doesn't
    // come through here — we get the queued-job JSON envelope.
    if (typeof enqueueRes !== "object" || !("job_id" in enqueueRes)) {
      throw new APIError(
        500,
        "Unexpected response shape from background PDF export",
      );
    }

    const { job_id } = enqueueRes;
    // Poll every 2 s for up to 5 minutes. WeasyPrint normally renders
    // in 1-2 s; the 5 min ceiling covers cold-start + heavy reports.
    const maxAttempts = 150;
    for (let i = 0; i < maxAttempts; i++) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      const status = await fetchJSON<{
        status: "queued" | "running" | "done" | "failed" | "unknown";
        result_url?: string;
        error?: string;
      }>(`/api/jobs/${job_id}/status`);

      if (status.status === "done" && status.result_url) {
        // Stream the artifact through the cookie-attached fetch so
        // the browser sends the auth cookie on the download.
        const legacyToken = useAuthStore.getState().token;
        const dl = await fetch(`${API_BASE}${status.result_url}`, {
          credentials: "include",
          headers: legacyToken
            ? { Authorization: `Bearer ${legacyToken}` }
            : {},
        });
        if (!dl.ok) throw new APIError(dl.status, "PDF download failed");
        const blob = await dl.blob();
        const filename =
          dl.headers
            .get("Content-Disposition")
            ?.match(/filename="([^"]+)"/)?.[1] || "aegis-report.pdf";
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        return;
      }
      if (status.status === "failed") {
        throw new APIError(500, status.error || "PDF generation failed");
      }
      if (status.status === "unknown") {
        throw new APIError(404, "Job not found — it may have expired");
      }
      // queued | running → keep polling
    }
    throw new APIError(504, "PDF generation timed out after 5 minutes");
  },
};

export const notificationsAPI = {
  list: (unreadOnly = false, limit = 50) =>
    fetchJSON<NotificationListResponse>(
      `/api/notifications/?unread_only=${unreadOnly}&limit=${limit}`,
    ),
  markRead: (id: string) =>
    fetchJSON<Notification>(`/api/notifications/${id}/read`, {
      method: "POST",
    }),
  markAllRead: () =>
    fetchJSON<void>("/api/notifications/read-all", { method: "POST" }),
  clearAll: () => fetchJSON<void>("/api/notifications/", { method: "DELETE" }),
};

export const savingsGoalsAPI = {
  list: () => fetchJSON("/api/savings-goals/"),
  create: (data: Record<string, unknown>) =>
    fetchJSON("/api/savings-goals/", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  get: (id: string) => fetchJSON(`/api/savings-goals/${id}`),
  update: (id: string, data: Record<string, unknown>) =>
    fetchJSON(`/api/savings-goals/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  contribute: (id: string, amount: number) =>
    fetchJSON(`/api/savings-goals/${id}/contribute`, {
      method: "POST",
      body: JSON.stringify({ amount }),
    }),
  delete: (id: string) => fetchDELETE(`/api/savings-goals/${id}`),
};

export const paymentsAPI = {
  config: () => fetchJSON("/api/payments/config"),
  list: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params).toString() : "";
    return fetchJSON(`/api/payments/${qs}`);
  },
  get: (id: string) => fetchJSON(`/api/payments/${id}`),
  createCheckout: (data: {
    amount: number;
    currency?: string;
    description?: string;
  }) =>
    fetchJSON("/api/payments/create-checkout-session", {
      method: "POST",
      body: JSON.stringify(data),
    }),
};

/**
 * Wire shape for /api/preferences. Field names mirror the backend's
 * snake_case schema; the app store translates to its camelCase `AppSettings`
 * shape at the persistence boundary.
 */
export interface PreferencesPayload {
  currency: string;
  default_date_range_days: number;
  items_per_page: number;
  ai_auto_suggestions: boolean;
  /** null = follow the server's env default. Send "" to clear an override. */
  ai_model: string | null;
  /** null = follow the server's env default. Send "" to clear an override. */
  ai_provider: string | null;
  /** null = follow the provider's default URL. Send "" to clear an override. */
  ai_base_url: string | null;
}

export const preferencesAPI = {
  get: () => fetchJSON<PreferencesPayload>("/api/preferences"),
  update: (data: Partial<PreferencesPayload>) =>
    fetchJSON<PreferencesPayload>("/api/preferences", {
      method: "PUT",
      body: JSON.stringify(data),
    }),
};

/**
 * Wire shape for /api/secrets. Note what is absent: no field ever carries a
 * plaintext secret. The endpoint is write-only.
 */
export interface SecretStatus {
  key_name: string;
  configured: boolean;
  /** `gsk_…4f2a`, or null when unset or undecryptable. */
  masked: string | null;
  /** False when a row exists but the encryption key changed underneath it. */
  decryptable: boolean;
}

export const secretsAPI = {
  list: () => fetchJSON<SecretStatus[]>("/api/secrets"),
  set: (keyName: string, value: string) =>
    fetchJSON<SecretStatus>(`/api/secrets/${keyName}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  clear: (keyName: string) =>
    fetchJSON<SecretStatus>(`/api/secrets/${keyName}`, { method: "DELETE" }),
};

export const investmentsAPI = {
  list: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params).toString() : "";
    return fetchJSON(`/api/investments/${qs}`);
  },
  get: (id: string) => fetchJSON(`/api/investments/${id}`),
  create: (data: Record<string, unknown>) =>
    fetchJSON("/api/investments/", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  update: (id: string, data: Record<string, unknown>) =>
    fetchJSON(`/api/investments/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  summary: () => fetchJSON("/api/investments/summary"),
  delete: (id: string) => fetchDELETE(`/api/investments/${id}`),
};

export const marketAPI = {
  search: (q: string) =>
    fetchJSON<SymbolSearchResponse>(
      "/api/market/search?q=" + encodeURIComponent(q),
    ),
  quote: (symbol: string) =>
    fetchJSON<QuoteResponse>(
      "/api/market/quote?symbol=" + encodeURIComponent(symbol),
    ),
  status: () => fetchJSON<MarketStatus>("/api/market/status"),
};

export const debtsAPI = {
  list: () => fetchJSON("/api/debts/"),
  create: (data: Record<string, unknown>) =>
    fetchJSON("/api/debts/", { method: "POST", body: JSON.stringify(data) }),
  get: (id: string) => fetchJSON(`/api/debts/${id}`),
  update: (id: string, data: Record<string, unknown>) =>
    fetchJSON(`/api/debts/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  makePayment: (id: string, amount: number) =>
    fetchJSON(`/api/debts/${id}/payment`, {
      method: "POST",
      body: JSON.stringify({ amount }),
    }),
  payoffPlan: (strategy = "avalanche", extraPayment = 0) =>
    fetchJSON(
      `/api/debts/payoff-plan?strategy=${strategy}&extra_payment=${extraPayment}`,
    ),
  delete: (id: string) => fetchDELETE(`/api/debts/${id}`),
};

export interface LineFinanceDestination {
  workspace_id: string;
  workspace_name: string;
  account_id: string;
  account_name: string;
  currency: "THB";
}
export interface LineFinanceStatus {
  configured: boolean;
  linked: boolean;
  currency: string;
  pending: number;
  destination: LineFinanceDestination | null;
  needs_destination_review: boolean;
  cash_enabled: boolean;
  delivery_configured: boolean;
  delivery: Record<string, number>;
}
export const lineFinanceAPI = {
  status: () => fetchJSON<LineFinanceStatus>("/api/line-finance/status"),
  linkCode: (body: {
    workspace_id: string;
    account_id: string;
    confirmed_currency: "THB";
  }) =>
    fetchJSON<{
      command: string;
      expires_in_seconds: number;
      destination: LineFinanceDestination;
    }>("/api/line-finance/link-code", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  disconnect: () => fetchDELETE("/api/line-finance/link"),
};

export const capabilitiesAPI = {
  get: () => fetchJSON<CapabilitiesResponse>("/api/capabilities"),
};

export const viewsAPI = {
  list: () => fetchJSON<MoneyViewSummary[]>("/api/views"),
  get: (slug: string) =>
    fetchJSON<MoneyViewResponse>(`/api/views/${encodeURIComponent(slug)}`),
  create: (payload: {
    slug: string;
    title: string;
    description?: string;
    is_default?: boolean;
    config?: MoneyViewConfig;
    raw?: string;
    format?: "auto" | "yaml" | "json";
  }) =>
    fetchJSON<MoneyViewResponse>("/api/views", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  update: (
    slug: string,
    payload: {
      title?: string;
      description?: string;
      is_default?: boolean;
      config?: MoneyViewConfig;
      raw?: string;
      format?: "auto" | "yaml" | "json";
    },
  ) =>
    fetchJSON<MoneyViewResponse>(`/api/views/${encodeURIComponent(slug)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  remove: (slug: string) =>
    fetchJSON<{ deleted: boolean; slug: string }>(
      `/api/views/${encodeURIComponent(slug)}`,
      { method: "DELETE" },
    ),
  render: (slug: string) =>
    fetchJSON<RenderedViewResponse>(
      `/api/views/${encodeURIComponent(slug)}/render`,
    ),
  validate: (payload: {
    config?: Record<string, unknown>;
    raw?: string;
    format?: "auto" | "yaml" | "json";
  }) =>
    fetchJSON<MoneyViewValidateResponse>("/api/views/validate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  preview: (payload: {
    title?: string;
    description?: string;
    config?: Record<string, unknown>;
    raw?: string;
    format?: "auto" | "yaml" | "json";
  }) =>
    fetchJSON<RenderedViewResponse>("/api/views/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  importView: (payload: {
    slug: string;
    title: string;
    description?: string;
    is_default?: boolean;
    raw: string;
    format?: "auto" | "yaml" | "json";
  }) =>
    fetchJSON<MoneyViewResponse>("/api/views/import", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  exportText: async (
    slug: string,
    format: "yaml" | "json" = "yaml",
  ): Promise<string> => {
    const legacyToken = useAuthStore.getState().token;
    const res = await fetch(
      `${API_BASE}/api/views/${encodeURIComponent(slug)}/export?format=${encodeURIComponent(format)}`,
      {
        credentials: "include",
        headers: legacyToken ? { Authorization: `Bearer ${legacyToken}` } : {},
      },
    );
    if (res.status === 401) {
      notifySessionExpired();
      useAuthStore.getState().logout();
      throw new APIError(401, "Session expired");
    }
    if (!res.ok) {
      let detail: string | undefined;
      try {
        const body = await res.json();
        detail = body.detail || body.message;
      } catch {}
      throw new APIError(res.status, `View export failed: ${res.status}`, detail);
    }
    return res.text();
  },
  presets: () => fetchJSON<ViewPresetResponse[]>("/api/views/presets"),
  applyPreset: (
    presetId: string,
    opts?: { slug?: string; set_default?: boolean },
  ) => {
    const params = new URLSearchParams();
    if (opts?.slug) params.set("slug", opts.slug);
    if (opts?.set_default !== undefined) {
      params.set("set_default", String(opts.set_default));
    }
    const qs = params.toString();
    return fetchJSON<MoneyViewResponse>(
      `/api/views/presets/${encodeURIComponent(presetId)}${qs ? `?${qs}` : ""}`,
      { method: "POST" },
    );
  },
};

// Shared authenticated request path for explicitly scoped cash-planning contracts.
export { fetchJSON };
