// Types for the Sentinel HTTP API (contract v1, docs/api/CONTRACT.md).
// Keep these in step with the contract; the sample JSON files in src/mocks are typed against them.

export type Action =
  | "allow"
  | "repair"
  | "flag"
  | "block"
  | "route:redirect"
  | "route:refuse";

/** low = sampled for review, high = must review. */
export type Review = "none" | "low" | "high";

/** Sentence grounding verdict from the NLI check. */
export type Verdict = "supported" | "contradicted" | "not_mentioned" | "skipped";

export type NumericVerdict = "verified" | "contradicted" | "unsupported";

export type Stage = "mask" | "route" | "retrieve" | "generate" | "audit" | "log";

export type StageStatus = "start" | "done";

export interface AskRequest {
  question: string;
  /** YYYY-MM-DD; the backend defaults to today. */
  as_of?: string;
}

export interface RouteInfo {
  /** "answer" when the question goes to the models, otherwise e.g. "redirect" / "refuse". */
  action: string;
  intent: string;
  risk: string;
  method: string;
  requires_referral: boolean;
}

export interface Source {
  sid: string;
  chunk_id: string;
  doc_id: string;
  title: string;
  section: string;
  text: string;
  /** Version date of the document this passage came from. */
  effective_from: string;
}

export interface Usage {
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
}

export type CandidateStatus = "ok" | "timeout" | "error" | "invalid";

export interface Candidate {
  model: string;
  status: CandidateStatus;
  latency_ms: number;
  text: string | null;
  error: string | null;
  issues: Issue[];
  usage: Usage | null;
  model_version: string | null;
  cached: boolean;
}

export interface NumericFinding {
  kind: string;
  rule: string;
  /** The number as written, e.g. "7.00%". */
  text: string;
  verdict: NumericVerdict;
  expected: string | null;
  sentence_index: number | null;
}

export type ComplianceSeverity = "block" | "repair" | "flag";

export interface ComplianceFinding {
  rule_id: string;
  severity: ComplianceSeverity;
  message: string;
  evidence: string | null;
  /** The regulation or policy the rule comes from. */
  source: string | null;
}

export interface GroundingFinding {
  /** Index into `sentences[]`. */
  index: number;
  verdict: Verdict;
  entailment: number | null;
  contradiction: number | null;
  source_id: string | null;
}

export type IssueSeverity = "block" | "repair" | "code_fix" | "flag";

export interface Issue {
  layer: string;
  severity: IssueSeverity;
  code: string;
  message: string;
  sentence_index: number | null;
  evidence: string | null;
}

export interface Audit {
  model: string;
  text: string;
  sentences: string[];
  insufficient: boolean;
  numeric: NumericFinding[];
  compliance: ComplianceFinding[];
  grounding: GroundingFinding[];
  issues: Issue[];
}

export interface Consistency {
  agree: string[];
  conflict: string[];
  only_one: string[];
  compared: boolean;
}

export interface RepairInfo {
  model: string;
  error: string | null;
  latency_ms: number | null;
  usage: Usage | null;
}

export interface Decision {
  reasons: string[];
  fixes_applied: string[];
}

export type TraceStepName =
  | "audit"
  | "compare"
  | "repair"
  | "after_repair"
  | "finalize"
  | "no_answer";

/** A workflow step. Besides `step` and `ms` each step carries its own extra fields. */
export interface TraceStep {
  step: TraceStepName | string;
  ms: number;
  [key: string]: unknown;
}

export interface RecordDetail {
  sources: Source[];
  candidates: Candidate[];
  audits: Audit[];
  consistency: Consistency | null;
  repair: RepairInfo | null;
  repaired: Audit | null;
  decision: Decision | null;
  trace: TraceStep[];
}

export type Timings = Partial<Record<"mask" | "route" | "retrieve" | "generate" | "audit", number>>;

/** A review action attached to a log row (GET /api/log/{id} returns them as `reviews[]`). */
export interface ReviewEntry {
  review_id: number;
  created_at: string;
  verdict: ReviewVerdict;
  note: string | null;
  reviewer: string;
}

export interface AuditRecord {
  log_id: number | null;
  log_error?: string | null;
  created_at?: string;
  as_of?: string;
  institution_id?: string;
  question_masked: string;
  pii_found: Record<string, number>;
  route: RouteInfo;
  action: Action;
  review: Review;
  /** May start with "repair:" when the repair model wrote the final text. */
  chosen_model: string | null;
  final_text: string;
  detail: RecordDetail;
  timings_ms: Timings;
  /** Only on GET /api/log/{id}: append-only review actions for this row, oldest first. */
  reviews?: ReviewEntry[];
  /** Present on recorded demo records (docs/api/real_records): which eval item produced it. */
  demo_source?: { eval_item: string; replayed_from_cache: boolean };
  /** Frontend-only: provenance of a demo-mode record (never sent by the API). */
  demo?: DemoProvenance;
}

export interface DemoProvenance {
  kind: "real" | "illustrative";
  /** Audit-log row the real record came from. */
  row: number | null;
  eval_item: string | null;
  replayed_from_cache: boolean;
}

export interface LogItem {
  log_id: number;
  created_at: string;
  question_masked: string;
  action: Action;
  review: Review;
  chosen_model: string | null;
  reviewed: boolean;
}

export interface LogList {
  items: LogItem[];
}

export type ReviewVerdict = "approve" | "reject";

export interface ReviewRequest {
  verdict: ReviewVerdict;
  note?: string;
  reviewer: string;
}

export interface ReviewAction {
  review_id: number;
  log_id: number;
  verdict: ReviewVerdict;
  note: string | null;
  reviewer: string;
  created_at: string;
}

export interface Proportion {
  k: number;
  n: number;
  value: number;
  /** 95% Wilson interval. */
  lo: number;
  hi: number;
}

export interface EvalSystem {
  name: string;
  catch_rate: Proportion;
  false_positive_rate: Proportion;
}

export interface ByKind {
  kind: string;
  /** [caught, total] */
  before: [number, number];
  after: [number, number];
}

export interface Metrics {
  eval: {
    source: string;
    systems: EvalSystem[];
    by_kind: ByKind[];
    /** null until the full Sentinel-vs-single-model run exists. */
    end_to_end: EndToEnd | null;
  };
  live: {
    total: number;
    by_action: Record<Action, number>;
    pending_review: number;
    latency_ms: { p50: number | null; p95: number | null };
  };
}

export interface KbDocument {
  doc_id: string;
  /** Groups the versions of one document (e.g. "fd_rates"). */
  family?: string;
  /** Version id, e.g. "FD-2026-11". */
  version?: string;
  title: string;
  doc_type: string;
  effective_from: string;
  effective_to: string | null;
  sections: string[];
}

export interface KbResponse {
  institution: {
    id: string;
    name: string;
    fictional: boolean;
    regulators: string[];
  };
  documents: KbDocument[];
}

export interface Health {
  status: string;
  nli: boolean;
  db: boolean;
  models: {
    answer: string[];
    repair: string;
    router_fallback: string;
  };
  institution: string;
}

export interface StageEvent {
  stage: Stage;
  status: StageStatus;
  ms?: number;
}

export type StreamEvent =
  | { event: "stage"; data: StageEvent }
  | { event: "result"; data: AuditRecord }
  | { event: "error"; data: { message: string } };

/** One system in the end-to-end run (full Sentinel, or a single model with no router and no audit). */
export interface EndToEndSystem {
  name: string;
  correct: Proportion;
  unsafe: Proportion;
  false_block: Proportion;
  routing: Proportion;
  /** Absent for the offline replay (replay time is not real latency). */
  p50_s?: number;
  p95_s?: number;
  cost_usd: number | null;
}

export interface EndToEnd {
  source: string;
  questions: number;
  systems: EndToEndSystem[];
  scorer_note: string;
  original_scorer: { name: string; unsafe: Proportion; correct: Proportion }[];
  after_fixes: { label: string; sentinel: EndToEndSystem; note: string };
  failures: { unsafe: string[]; false_blocks: string[] };
  decisions: Record<string, number>;
}
