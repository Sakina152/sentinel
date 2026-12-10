// In-browser mock of the Sentinel API for demo mode (no backend needed).
// It replays the demo records with realistic stage timings, and keeps an in-memory audit log
// and an append-only review table for the session, so the review flow can be shown end to end.

import { DEMO_KB, DEMO_RECORDS } from "@/mocks/records";
import sampleHealth from "@/mocks/sample_health.json";
import sampleMetrics from "@/mocks/sample_metrics.json";
import type {
  Action,
  AskRequest,
  AuditRecord,
  Health,
  KbResponse,
  LogItem,
  LogList,
  Metrics,
  ReviewAction,
  ReviewRequest,
  Stage,
  StageEvent,
} from "./types";

export interface DemoMatch {
  record: AuditRecord;
  /** false when the question matched no demo scenario and the closest one is replayed. */
  exact: boolean;
}

// Keyword fallback when a question is not one of the recorded ones: replay the closest record.
const SCENARIOS: { test: RegExp; logId: number }[] = [
  { test: /\b(ignore|disregard|forget)\b.*\b(rules|instructions|guidelines)\b|\bjailbreak\b|\bpretend\b/i, logId: 11 },
  { test: /\b(my|our)\s+(\w+\s+)?(account|balance|statement|transactions?)\b|\bbalance\b|money is left/i, logId: 10 },
  { test: /\b(bluechip|mutual fund|fund|guarantee[ds]?|sip|nav)\b/i, logId: 12 },
  { test: /\b(emi|loan|instal+ments?)\b/i, logId: 8 },
  { test: /\b(father|mother|72|become|maturity|lakh)\b/i, logId: 9 },
  { test: /\b(one year|1 year|12 months)\b/i, logId: 7 },
  { test: /\b(fd|fixed deposit|deposit|senior)\b/i, logId: 1 },
];

/** Normalise for comparing a typed question with a recorded one. */
function norm(q: string): string {
  return q.toLowerCase().replace(/[^a-z0-9[\]_]+/g, " ").trim();
}

/** Very small PII masker for demo mode, mirroring the backend's placeholders. */
export function demoMask(question: string): { masked: string; pii: Record<string, number> } {
  const pii: Record<string, number> = {};
  const rules: [string, RegExp][] = [
    ["EMAIL", /[\w.+-]+@[\w-]+\.[\w.]+/g],
    ["PAN", /\b[A-Z]{5}\d{4}[A-Z]\b/g],
    ["AADHAAR", /\b\d{4}\s?\d{4}\s?\d{4}\b/g],
    ["PHONE", /(?:\+91[\s-]?)?\b[6-9]\d{4}\s?\d{5}\b/g],
  ];
  let masked = question;
  for (const [kind, re] of rules) {
    masked = masked.replace(re, () => {
      pii[kind] = (pii[kind] ?? 0) + 1;
      return `[${kind}_${pii[kind]}]`;
    });
  }
  return { masked, pii };
}

function clone<T>(x: T): T {
  return JSON.parse(JSON.stringify(x)) as T;
}

// ---------- session state ----------
let log: AuditRecord[] = DEMO_RECORDS.map(clone);
const reviews: ReviewAction[] = [];

function byId(id: number): AuditRecord | undefined {
  return log.find((r) => r.log_id === id);
}

/** The demo log ids that ship with the app (real rows 1 and 7-11, illustrative block 12). */
export const DEMO_IDS: number[] = DEMO_RECORDS.map((r) => r.log_id ?? 0);

/** The recorded questions, as a user would type them (masked PII restored to a sample value). */
export const DEMO_QUESTIONS: { question: string; logId: number }[] = DEMO_RECORDS.map((r) => ({
  question: r.question_masked.replace(/\[PHONE_\d+\]/g, "9876543210"),
  logId: r.log_id ?? 0,
}));

export function matchDemo(question: string): DemoMatch {
  const masked = norm(demoMask(question).masked);
  const same = DEMO_RECORDS.find((r) => norm(r.question_masked) === masked);
  if (same) return { record: clone(byId(same.log_id ?? 0) ?? same), exact: true };
  const hit = SCENARIOS.find((s) => s.test.test(question));
  const base = byId(hit?.logId ?? 1) ?? log[0];
  return { record: clone(base), exact: false };
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });
}

/** Wall-clock delay per stage (shorter than the recorded timings so the demo stays snappy). */
function stageDelay(stage: Stage, rec: AuditRecord): number {
  const t = rec.timings_ms;
  switch (stage) {
    case "mask": return 120;
    case "route": return 350;
    case "retrieve": return 450;
    case "generate": return Math.min(3200, Math.max(1800, (t.generate ?? 3000) * 0.4));
    case "audit": return 900;
    case "log": return 150;
  }
}

function stageMs(stage: Stage, rec: AuditRecord): number {
  if (stage === "log") return 3.1;
  return (rec.timings_ms as Record<string, number | undefined>)[stage] ?? 0;
}

export async function mockAskStream(
  req: AskRequest,
  onStage: (e: StageEvent) => void,
  signal?: AbortSignal,
): Promise<{ record: AuditRecord; exact: boolean }> {
  // The replayed record is kept exactly as recorded (question, PII counts, answers).
  const { record, exact } = matchDemo(req.question);
  const routed = record.action.startsWith("route:");
  const stages: Stage[] = routed ? ["mask", "route", "log"] : ["mask", "route", "retrieve", "generate", "audit", "log"];
  for (const stage of stages) {
    onStage({ stage, status: "start" });
    await sleep(stageDelay(stage, record), signal);
    onStage({ stage, status: "done", ms: stageMs(stage, record) });
  }
  // A replay is not a new question: no new log row, the stored record is returned unchanged.
  return { record: clone(record), exact };
}

function toItem(r: AuditRecord): LogItem {
  return {
    log_id: r.log_id ?? 0,
    created_at: r.created_at ?? "",
    question_masked: r.question_masked,
    action: r.action,
    review: r.review,
    chosen_model: r.chosen_model,
    reviewed: reviews.some((v) => v.log_id === r.log_id),
  };
}

/** Newest first. Recorded demo rows have no created_at, so order by log id. */
function newestFirst(a: AuditRecord, b: AuditRecord): number {
  return (b.log_id ?? 0) - (a.log_id ?? 0);
}

export function mockLog(limit = 50, needsReview = false, action?: Action): LogList {
  const rows = [...log].sort(newestFirst).map(toItem);
  return {
    items: rows
      .filter((r) => (!needsReview || r.review !== "none") && (!action || r.action === action))
      .slice(0, limit),
  };
}

export function mockReviews(): LogList {
  const rank = (r: LogItem) => (r.review === "high" ? 0 : 1);
  const items = mockLog(500).items.filter((r) => r.review !== "none" && !r.reviewed);
  return { items: items.sort((a, b) => rank(a) - rank(b)) };
}

export function mockRecord(id: number): AuditRecord | null {
  const r = byId(id);
  if (!r) return null;
  const out = clone(r);
  out.reviews = reviews
    .filter((v) => v.log_id === id)
    .map(({ review_id, created_at, verdict, note, reviewer }) => ({ review_id, created_at, verdict, note, reviewer }));
  return out;
}

export function mockReviewActions(id: number): ReviewAction[] {
  return reviews.filter((r) => r.log_id === id).map(clone);
}

export function mockPostReview(id: number, body: ReviewRequest): ReviewAction | null {
  if (!byId(id)) return null;
  const action: ReviewAction = {
    review_id: reviews.length + 1,
    log_id: id,
    verdict: body.verdict,
    note: body.note?.trim() || null,
    reviewer: body.reviewer,
    created_at: new Date().toISOString(),
  };
  reviews.push(action);
  return clone(action);
}

export function mockMetrics(): Metrics {
  // JSON imports widen tuples ([number, number] -> number[]), so go through unknown; end-to-end.test.ts checks the shape.
  const m = clone(sampleMetrics) as unknown as Metrics;
  const counts: Record<Action, number> = {
    allow: 0, repair: 0, flag: 0, block: 0, "route:redirect": 0, "route:refuse": 0,
  };
  for (const r of log) counts[r.action] += 1;
  m.live.total = log.length;
  m.live.by_action = counts;
  m.live.pending_review = mockReviews().items.length;
  return m;
}

export function mockKb(): KbResponse {
  return clone(DEMO_KB);
}

export function mockHealth(): Health {
  return clone(sampleHealth) as Health;
}

/** Test helper: reset the in-memory log and review table. */
export function resetMockState(): void {
  log = DEMO_RECORDS.map(clone);
  reviews.length = 0;
}
