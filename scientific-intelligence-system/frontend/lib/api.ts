// Client for the SIS REST API, reached through the same-origin /sis proxy
// (next.config.ts). The API key lives in sessionStorage for this browser tab only: it is
// sent as a header, never placed in a URL, and is forgotten when the tab closes.

const BASE = "/sis/api/v1";
const KEY_NAME = "sis.apiKey";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly blockedBySafety = false,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Fetcher = (url: string, init?: RequestInit) => Promise<Response>;
type Query = Record<string, string | number | boolean>;

/** Read the human-readable reason out of an error body, whatever its shape. */
export function errorMessage(status: number, body: unknown): string {
  const detail = typeof body === "object" && body !== null ? (body as { detail?: unknown }).detail : null;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => {
        const field = (item.loc ?? []).filter((part) => part !== "body" && part !== "query").join(".");
        return field ? `${field}: ${item.msg}` : String(item.msg);
      })
      .join("; ");
  }
  if (typeof detail === "object" && detail !== null) {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string" && message) return message;
  }
  if (status === 500 && typeof body === "string") {
    return "The backend could not be reached. Check that the SIS API is running.";
  }
  return `The request failed (HTTP ${status}).`;
}

export function createClient(getKey: () => string | null, fetcher: Fetcher = fetch) {
  async function request<T>(method: string, path: string, query?: Query, body?: unknown): Promise<T> {
    const key = getKey();
    if (!key) throw new ApiError(401, "No API key in this session.");
    const search = query
      ? "?" + new URLSearchParams(Object.entries(query).map(([k, v]) => [k, String(v)])).toString()
      : "";
    let response: Response;
    try {
      response = await fetcher(BASE + path + search, {
        method,
        headers: {
          "x-api-key": key,
          accept: "application/json",
          ...(body === undefined ? {} : { "content-type": "application/json" }),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        cache: "no-store",
      });
    } catch {
      throw new ApiError(0, "The interface server could not be reached.");
    }
    if (response.status === 204) return undefined as T;
    const text = await response.text();
    let parsed: unknown = text;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      /* not JSON: keep the text */
    }
    if (!response.ok) {
      const detail = (parsed as { detail?: { assessment?: unknown } } | null)?.detail;
      const blocked = response.status === 403 && typeof detail === "object" && detail !== null
        && "assessment" in detail;
      throw new ApiError(response.status, errorMessage(response.status, parsed), blocked);
    }
    return parsed as T;
  }

  return {
    get: <T>(path: string, query?: Query) => request<T>("GET", path, query),
    post: <T>(path: string, body?: unknown) => request<T>("POST", path, undefined, body),
    patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, undefined, body),
    delete: (path: string) => request<void>("DELETE", path),
  };
}

export const session = {
  get: (): string | null =>
    typeof window === "undefined" ? null : window.sessionStorage.getItem(KEY_NAME),
  set: (key: string) => window.sessionStorage.setItem(KEY_NAME, key),
  clear: () => window.sessionStorage.removeItem(KEY_NAME),
};

export const api = createClient(session.get);
