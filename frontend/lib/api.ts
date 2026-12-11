/**
 * Browser API client. Requests go to same-origin `/api/v1/*`, which Next.js rewrites to
 * the FastAPI backend, so the httpOnly session cookie is sent automatically and no
 * token is ever readable from JavaScript.
 */

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const STEP_TAGS = new Set(["notify", "request_approval", "wait", "condition"]);

/** "Step 2 › title: String should have at least 2 characters" from a FastAPI 422 item. */
function describeValidation(d: { msg: string; loc?: (string | number)[] }): string {
  const msg = d.msg.replace(/^Value error, /, "");
  const parts: string[] = [];
  const loc = (d.loc ?? []).slice(d.loc?.[0] === "body" ? 1 : 0);
  for (let i = 0; i < loc.length; i++) {
    const part = loc[i];
    if (typeof part === "number") {
      const prev = String(loc[i - 1] ?? "");
      parts[parts.length - 1] = `${prev === "steps" ? "Step" : prev.replace(/_/g, " ")} ${part + 1}`;
    } else if (!STEP_TAGS.has(part)) parts.push(part.replace(/_/g, " "));
  }
  return parts.length ? `${parts.join(" › ")}: ${msg}` : msg;
}

type Query = Record<string, string | number | boolean | null | undefined>;

function buildUrl(path: string, query?: Query): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  const s = qs.toString();
  return `/api/v1${path}${s ? `?${s}` : ""}`;
}

async function request<T>(method: string, path: string, opts: { query?: Query; body?: unknown } = {}): Promise<T> {
  const form = opts.body instanceof FormData;
  const res = await fetch(buildUrl(path, opts.query), {
    method,
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      // CSRF defence: the backend rejects cookie-authenticated writes without this header.
      "X-Requested-With": "RayHR",
      // For FormData the browser sets the multipart boundary itself.
      ...(opts.body !== undefined && !form ? { "Content-Type": "application/json" } : {}),
    },
    body: opts.body === undefined ? undefined : form ? (opts.body as FormData) : JSON.stringify(opts.body),
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    if (typeof data?.detail === "string") message = data.detail;
    else if (Array.isArray(data?.detail)) message = data.detail.map(describeValidation).join("; ");
    throw new ApiError(res.status, message, data?.code);
  }
  return data as T;
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>("GET", path, { query }),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, { body }),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, { body }),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, { body }),
  delete: <T = void>(path: string) => request<T>("DELETE", path),
  /** Multipart upload. */
  upload: <T>(path: string, form: FormData) => request<T>("POST", path, { body: form }),
};

/** Same-origin URL for a file download; the session cookie authorises it. */
export const downloadUrl = (path: string) => `/api/v1${path}`;
