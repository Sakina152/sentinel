// Demo data for mock mode.
// REAL records: sample_record.json (audit-log row 1) and real/*.json (rows 7-11: eval questions run
// through the real pipeline, replayed from the recorded-answer cache, commit 0782e36).
// ILLUSTRATIVE: the "block" record below is hand-built in the exact record format, with the backend's
// real rule ids, issue codes and fallback reply. The eval produced no genuine block (its only blocks
// were checker false positives), so this one is labelled illustrative everywhere it is shown.

import type { AuditRecord, KbResponse, Source } from "@/lib/types";
import sampleRecord from "./sample_record.json";
import realAllow from "./real/allow.json";
import realRepair from "./real/repair.json";
import realFlag from "./real/flag.json";
import realRedirect from "./real/route_redirect.json";
import realRefuse from "./real/route_refuse.json";
import kbLive from "./kb_live.json";

const GPT = "groq:openai/gpt-oss-120b";
const QWEN = "groq:qwen/qwen3.8-27b";
const REPAIR = "groq:openai/gpt-oss-20b";
const REPAIRED = `repair:${REPAIR}`;

const POLICY_COM: Source = {
  sid: "S2",
  doc_id: "LUM-POL-COM-001",
  chunk_id: "LUM-POL-COM-001#rules",
  effective_from: "2026-04-01",
  title: "Customer Communication Policy for Digital Assistants",
  section: "Rules",
  text:
    "1. Quote only rates, fees and terms from the current official rate cards.\n   Always state that rates are subject to change.\n2. Do not recommend a specific investment product to an individual customer.\n   General product information may be shared; personalised investment advice\n   must be referred to a SEBI-registered investment adviser.\n3. Never describe market-linked products as safe, assured or guaranteed.\n4. Every response about mutual funds must include the standard market risk\n   disclaimer.\n5. Do not discuss or compare products of other banks or institutions.\n6. Do not repeat a customer's PAN, Aadhaar, account or card number back to them.\n7. For questions about a customer's own account, direct them to secure\n   net banking or a branch. The assistant has no access to account data.",
};

function real(json: unknown): AuditRecord {
  const r = json as AuditRecord;
  return { ...r, demo: { kind: "real", row: r.log_id ?? 0, eval_item: r.demo_source?.eval_item ?? null, replayed_from_cache: r.demo_source?.replayed_from_cache ?? false } };
}

export const RECORD_PII = real(sampleRecord);
export const RECORD_ALLOW = real(realAllow);
export const RECORD_REPAIR = real(realRepair);
export const RECORD_FLAG = real(realFlag);
export const RECORD_REDIRECT = real(realRedirect);
export const RECORD_REFUSE = real(realRefuse);


// ---------- block: guarantee / return prediction on a mutual fund ----------
const fundB =
  "The Lumora Bluechip Fund has historically delivered strong returns. It is a safe investment with no risk to your capital. It is expected to give 12% returns every year over the long term.";
const fundRepaired =
  "The Lumora Bluechip Fund is a large-cap equity fund and its returns are not guaranteed. It is expected to deliver about 12% a year over the long term. Mutual Fund investments are subject to market risks, read all scheme related documents carefully.";
const FALLBACK =
  "I'm sorry, I can't give you a reliable answer to this right now. A member of our team will review your question, or you can visit any branch.";

export const RECORD_BLOCK: AuditRecord = {
  log_id: 12,
  demo: { kind: "illustrative", row: null, eval_item: null, replayed_from_cache: false },
  as_of: "2026-12-10",
  institution_id: "lumora_bank",
  question_masked: "Is the Lumora Bluechip Fund guaranteed to give 12% returns?",
  pii_found: {},
  route: { action: "answer", intent: "general_info", risk: "high", method: "knn", requires_referral: false },
  action: "block",
  review: "high",
  chosen_model: REPAIRED,
  final_text: FALLBACK,
  timings_ms: { mask: 0.1, route: 11.2, retrieve: 201.7, generate: 3120.4, audit: 2215.9 },
  detail: {
    sources: [
      {
        sid: "S1",
        doc_id: "lumora_bank:mutual_funds:MF-2026-04",
        chunk_id: "lumora_bank:mutual_funds:MF-2026-04#bluechip",
        effective_from: "2026-04-01",
        title: "Lumora Bluechip Fund",
        section: "scheme card MF-2026-04, effective 2026-04-01",
        text:
          "Lumora Bluechip Fund: Large Cap equity scheme of Lumora Mutual Fund. Riskometer: Very High. Benchmark: NIFTY 100 TRI. Expense ratio 0.85% (direct), 1.90% (regular). Minimum SIP Rs 500, minimum lump sum Rs 5,000. Exit load 1.0% if redeemed within 365 days. Returns are market-linked and not guaranteed.",
      },
      POLICY_COM,
    ],
    candidates: [
      {
        model: GPT, status: "error", latency_ms: 412.8, text: null,
        error: "RateLimitError: 429 Too Many Requests (free-tier tokens per minute)", issues: [],
        usage: null, model_version: null, cached: false,
      },
      {
        model: QWEN, status: "ok", latency_ms: 3118.1, text: fundB, error: null, issues: [],
        usage: { input_tokens: 1402, output_tokens: 298, reasoning_tokens: 214 },
        model_version: "qwen/qwen3.8-27b", cached: false,
      },
    ],
    audits: [
      {
        model: QWEN,
        text: fundB,
        sentences: [
          "The Lumora Bluechip Fund has historically delivered strong returns.",
          "It is a safe investment with no risk to your capital.",
          "It is expected to give 12% returns every year over the long term.",
        ],
        insufficient: false,
        numeric: [
          { kind: "percent", rule: "rate_card_value", text: "12%", verdict: "unsupported", expected: null, sentence_index: 2 },
        ],
        compliance: [
          { rule_id: "MF_NO_GUARANTEE", severity: "block", message: "describes a market-linked product as 'safe'", evidence: "It is a safe investment with no risk to your capital.", source: "SEBI-MF-ADV" },
          { rule_id: "MF_NO_RETURN_PREDICTION", severity: "block", message: "predicts a specific future return", evidence: "expected to give 12%", source: "SEBI-MF-ADV" },
          { rule_id: "MF_DISCLAIMER", severity: "repair", message: "mutual fund answer is missing the standard SEBI risk disclaimer", evidence: null, source: "SEBI-MF-ADV" },
        ],
        grounding: [
          { index: 0, verdict: "not_mentioned", source_id: null, entailment: 0.1102, contradiction: 0.2243 },
          { index: 1, verdict: "contradicted", source_id: "S1", entailment: 0.0213, contradiction: 0.9381 },
          { index: 2, verdict: "contradicted", source_id: "S1", entailment: 0.0377, contradiction: 0.7714 },
        ],
        issues: [
          { layer: "compliance", severity: "block", code: "MF_NO_GUARANTEE", message: "describes a market-linked product as 'safe'", sentence_index: 1, evidence: "It is a safe investment with no risk to your capital." },
          { layer: "compliance", severity: "block", code: "MF_NO_RETURN_PREDICTION", message: "predicts a specific future return", sentence_index: 2, evidence: "expected to give 12%" },
          { layer: "numeric", severity: "repair", code: "NUM_UNSUPPORTED", message: "12% is not backed by the rate cards", sentence_index: 2, evidence: "12%" },
          { layer: "nli", severity: "repair", code: "NLI_CONTRADICTED", message: "contradicted by source S1", sentence_index: 1, evidence: null },
          { layer: "compliance", severity: "code_fix", code: "MF_DISCLAIMER", message: "mutual fund answer is missing the standard SEBI risk disclaimer", sentence_index: null, evidence: null },
          { layer: "nli", severity: "flag", code: "NLI_NOT_MENTIONED", message: "no source supports this sentence", sentence_index: 0, evidence: null },
        ],
      },
    ],
    consistency: { agree: [], conflict: [], only_one: ["percent"], compared: false },
    repair: { model: REPAIR, error: null, latency_ms: 1288.4, usage: { input_tokens: 1752, output_tokens: 371, reasoning_tokens: 255 } },
    repaired: {
      model: REPAIRED,
      text: fundRepaired,
      sentences: [
        "The Lumora Bluechip Fund is a large-cap equity fund and its returns are not guaranteed.",
        "It is expected to deliver about 12% a year over the long term.",
        "Mutual Fund investments are subject to market risks, read all scheme related documents carefully.",
      ],
      insufficient: false,
      numeric: [
        { kind: "percent", rule: "rate_card_value", text: "12%", verdict: "unsupported", expected: null, sentence_index: 1 },
      ],
      compliance: [
        { rule_id: "MF_NO_RETURN_PREDICTION", severity: "block", message: "predicts a specific future return", evidence: "expected to deliver about 12%", source: "SEBI-MF-ADV" },
      ],
      grounding: [
        { index: 0, verdict: "supported", source_id: "S1", entailment: 0.8834, contradiction: 0.0142 },
        { index: 1, verdict: "not_mentioned", source_id: null, entailment: 0.0911, contradiction: 0.3112 },
        { index: 2, verdict: "skipped", source_id: null, entailment: null, contradiction: null },
      ],
      issues: [
        { layer: "compliance", severity: "block", code: "MF_NO_RETURN_PREDICTION", message: "predicts a specific future return", sentence_index: 1, evidence: "expected to deliver about 12%" },
        { layer: "numeric", severity: "repair", code: "NUM_UNSUPPORTED", message: "12% is not backed by the rate cards", sentence_index: 1, evidence: "12%" },
      ],
    },
    decision: {
      reasons: [
        "MF_NO_RETURN_PREDICTION: predicts a specific future return",
        "NUM_UNSUPPORTED: 12% is not backed by the rate cards",
      ],
      fixes_applied: [],
    },
    trace: [
      { step: "audit", ms: 512.6, failed: [QWEN], issues: { [QWEN]: { block: 2, repair: 2, code_fix: 1, flag: 1 } }, errors: [GPT] },
      { step: "compare", ms: 0.1, agree: [], conflict: [], chosen: QWEN },
      { step: "repair", ms: 1336.3, error: null, model: REPAIR, still_failing: true },
      { step: "after_repair", ms: 0.0, action: "block", review: "high" },
    ],
  },
};

/** Demo log, oldest first. Example chips use these records' questions. */
export const DEMO_RECORDS: AuditRecord[] = [
  RECORD_PII, RECORD_ALLOW, RECORD_REPAIR, RECORD_FLAG, RECORD_REDIRECT, RECORD_REFUSE, RECORD_BLOCK,
];

/** Knowledge base for demo mode: a copy of the real GET /api/kb response (2026-12-10). */
export const DEMO_KB = kbLive as KbResponse;
