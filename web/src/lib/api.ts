// The Sentinel API client. One interface, two implementations: the real backend over HTTP,
// and an in-browser mock (demo mode) built from the contract's sample responses.

import * as mock from "./mock";
import { readSse } from "./sse";
import type {
  Action,
  AskRequest,
  AuditRecord,
  Health,
  KbResponse,
  LogList,
  Metrics,
  RecordDetail,
  ReviewAction,
  ReviewRequest,
  StageEvent,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "").trim().replace(/\/+$/, "");
export const HAS_BACKEND = API_URL.length > 0;

export type ApiErrorKind = "quota" | "down" | "not_found" | "bad_request" | "server" | "stream";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public kind: ApiErrorKind,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function kindFor(status: number): ApiErrorKind {
  if (status === 429) return "quota";
  if (status === 503 || status === 502 || status === 504) return "down";
  if (status === 404) return "not_found";
  if (status === 400 || status === 422) return "bad_request";
  return "server";
}

/** A message a customer-facing UI can show for any thrown error. */
export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    switch (err.kind) {
      case "quota":
        // The backend's 429 detail is human-readable (rate limit / daily budget): show it as-is.
        return err.message && !/^HTTP \d+$/.test(err.message)
          ? err.message
          : "Free-tier model quota reached. Please try again in a minute.";
      case "down":
        return "The Sentinel backend is not reachable right now. You can switch to demo mode to explore with recorded data.";
      case "not_found":
        return "That audit record was not found.";
      case "bad_request":
        return err.message || "The request was not valid.";
      default:
        return err.message || "Something went wrong on the server.";
    }
  }
  if (err instanceof Error) return err.message;
  return "Unknown error.";
}

async function readDetail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (body.detail) return JSON.stringify(body.detail);
  } catch {
    /* not JSON */
  }
  return `HTTP ${res.status}`;
}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("Backend unreachable", 0, "down");
  }
  if (!res.ok) throw new ApiError(await readDetail(res), res.status, kindFor(res.status));
  return (await res.json()) as T;
}

/** Fill in missing detail fields so components never crash on a routed or partial record. */
export function normalizeRecord(r: AuditRecord): AuditRecord {
  const d: Partial<RecordDetail> = r.detail ?? {};
  return {
    ...r,
    pii_found: r.pii_found ?? {},
    reviews: r.reviews ?? [],
    timings_ms: r.timings_ms ?? {},
    detail: {
      sources: d.sources ?? [],
      candidates: d.candidates ?? [],
      audits: d.audits ?? [],
      consistency: d.consistency ?? null,
      repair: d.repair ?? null,
      repaired: d.repaired ?? null,
      decision: d.decision ?? null,
      trace: d.trace ?? [],
    },
  };
}

export interface StreamHandlers {
  onStage: (e: StageEvent) => void;
}

export interface AskResult {
  record: AuditRecord;
  /** Demo mode only: false when the question was not one of the recorded scenarios. */
  exact: boolean;
}

export interface SentinelApi {
  demo: boolean;
  health(): Promise<Health>;
  askStream(req: AskRequest, h: StreamHandlers, signal?: AbortSignal): Promise<AskResult>;
  log(params?: { limit?: number; needs_review?: boolean; action?: Action }): Promise<LogList>;
  record(id: number): Promise<AuditRecord>;
  reviews(): Promise<LogList>;
  review(id: number, body: ReviewRequest): Promise<ReviewAction>;
  metrics(): Promise<Metrics>;
  kb(): Promise<KbResponse>;
}

export const httpApi: SentinelApi = {
  demo: false,
  health: () => http<Health>("/api/health"),
  async askStream(req, h, signal) {
    let res: Response;
    try {
      res = await fetch(`${API_URL}/api/ask/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify(req),
        signal,
      });
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") throw e;
      throw new ApiError("Backend unreachable", 0, "down");
    }
    if (!res.ok) throw new ApiError(await readDetail(res), res.status, kindFor(res.status));
    if (!res.body) throw new ApiError("The response had no body", 0, "stream");
    for await (const ev of readSse(res.body, signal)) {
      let data: unknown;
      try {
        data = JSON.parse(ev.data);
      } catch {
        continue; // ignore a malformed event rather than fail the whole answer
      }
      if (ev.event === "stage") h.onStage(data as StageEvent);
      else if (ev.event === "result") return { record: normalizeRecord(data as AuditRecord), exact: true };
      else if (ev.event === "error") {
        const message = (data as { message?: string }).message ?? "The pipeline failed";
        const quota = /429|quota|rate.?limit/i.test(message);
        throw new ApiError(message, quota ? 429 : 0, quota ? "quota" : "stream");
      }
    }
    throw new ApiError("The stream ended before a result arrived", 0, "stream");
  },
  log: (p = {}) => {
    const q = new URLSearchParams();
    if (p.limit) q.set("limit", String(p.limit));
    if (p.needs_review !== undefined) q.set("needs_review", String(p.needs_review));
    if (p.action) q.set("action", p.action);
    const qs = q.toString();
    return http<LogList>(`/api/log${qs ? `?${qs}` : ""}`);
  },
  record: async (id) => normalizeRecord(await http<AuditRecord>(`/api/log/${id}`)),
  reviews: () => http<LogList>("/api/reviews"),
  review: (id, body) => http<ReviewAction>(`/api/reviews/${id}`, { method: "POST", body: JSON.stringify(body) }),
  metrics: () => http<Metrics>("/api/metrics"),
  kb: () => http<KbResponse>("/api/kb"),
};

const tick = () => new Promise((r) => setTimeout(r, 250));

const demoApi: SentinelApi = {
  demo: true,
  health: async () => (await tick(), mock.mockHealth()),
  async askStream(req, h, signal) {
    const { record, exact } = await mock.mockAskStream(req, h.onStage, signal);
    return { record: normalizeRecord(record), exact };
  },
  log: async (p = {}) => (await tick(), mock.mockLog(p.limit ?? 50, p.needs_review ?? false, p.action)),
  async record(id) {
    await tick();
    const r = mock.mockRecord(id);
    if (!r) throw new ApiError(`log row ${id} not found`, 404, "not_found");
    return normalizeRecord(r);
  },
  reviews: async () => (await tick(), mock.mockReviews()),
  async review(id, body) {
    await tick();
    const r = mock.mockPostReview(id, body);
    if (!r) throw new ApiError(`log row ${id} not found`, 404, "not_found");
    return r;
  },
  metrics: async () => (await tick(), mock.mockMetrics()),
  kb: async () => (await tick(), mock.mockKb()),
};

export function getApi(demo: boolean): SentinelApi {
  return demo || !HAS_BACKEND ? demoApi : httpApi;
}

