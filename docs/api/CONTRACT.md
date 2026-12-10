# Sentinel HTTP API: contract (v1)

The backend is FastAPI (`sentinel.api.app:app`). The frontend (`web/`) calls it at
`NEXT_PUBLIC_API_URL`. All bodies are JSON (UTF-8). Every example below has a real-shaped
sample file in this folder. When the backend isn't running, the UI can use these samples as mocks.

All text in responses is already **PII-masked** (`[PHONE_1]`, `[PAN_1]`…). The UI never receives raw personal data.
Errors: `{"detail": "<message>"}` with HTTP 400 (bad input), 404 (unknown id), 429 (provider quota hit,
retry later), 503 (a dependency is down).

## Shared types

`Action` = `"allow" | "repair" | "flag" | "block" | "route:redirect" | "route:refuse"`
- allow: the answer passed every check. repair: it was fixed (by code or by the repair model) and passed the re-check.
- flag: a safe partial answer (verified sentences only) was sent, and a human must review it.
- block: nothing from the models was sent; a fallback reply was used.
- route:redirect / route:refuse: the router answered with a canned reply (account questions, advice, out of scope).
  These have no model answers and no audit.

`Review` = `"none" | "low" | "high"` (low = sample for review; high = must review).

`Verdict` (sentence grounding) = `"supported" | "contradicted" | "not_mentioned" | "skipped"`.
`NumericVerdict` = `"verified" | "contradicted" | "unsupported"`.

## `GET /api/health` → `sample_health.json`

## `POST /api/ask`
Request: `{"question": "string, 1–1000 chars", "as_of": "YYYY-MM-DD (optional, default today)"}`
Response: an **AuditRecord** (`sample_record.json`), the same shape that is stored in the audit log:

| Field | Meaning |
|---|---|
| `log_id`, `log_error` | audit-log row id (`null` if the log write failed; then `log_error` holds the reason) |
| `chosen_model` | the model whose text was sent; `"repair:<model>"` when the repair model's rewrite was sent (the original pick is `trace[compare].chosen`) |
| `question_masked`, `pii_found` | the question after masking; counts per PII type, e.g. `{"PHONE": 1}` |
| `route` | `{action, intent, risk, method, requires_referral}` from the router |
| `action`, `review`, `chosen_model`, `final_text` | the decision and the text the customer sees |
| `detail.sources[]` | `{sid: "S1", chunk_id, doc_id, title, section, text, effective_from}`: the retrieved passages (with the document **version** date) |
| `detail.candidates[]` | each model's answer: `{model, status: ok/timeout/error/invalid, latency_ms, text, error, issues[], usage: {input_tokens, output_tokens, reasoning_tokens}, model_version, cached}` |
| `detail.audits[]` | per candidate: `{model, text, sentences[], insufficient, numeric[], compliance[], grounding[], issues[]}` |
| `audits[].numeric[]` | `{kind: percent/money/days/months/years/count, rule, text: "7.00%", verdict, expected, sentence_index}` |
| `audits[].compliance[]` | `{rule_id, severity: block/repair/flag, message, evidence, source}` (`source` = the regulation or policy) |
| `audits[].grounding[]` | `{index, verdict, entailment, contradiction, source_id}`. `index` points into `sentences[]`; scores are `null` for `skipped` (never scored) |
| `audits[].issues[]` | `{layer, severity: block/repair/code_fix/flag, code, message, sentence_index, evidence}` |
| `detail.consistency` | `{agree[], conflict[], only_one[], compared}`: do the two models state the same numbers |
| `detail.repair` | `null`, or `{model, error, latency_ms, usage}` |
| `detail.repaired` | `null`, or the audit of the repaired text (same shape as `audits[]`) |
| `detail.decision` | `{reasons[], fixes_applied[]}` |
| `detail.trace[]` | workflow steps in order: `{step, ms, ...}`. `compare` has `chosen` (the picked candidate's model), `agree`, `conflict`; `repair` has the repair model's result; `after_repair` / `finalize` have `action`, `review`, `fixes` |
| `timings_ms` | `{mask, route, retrieve, generate, audit}` |

## `POST /api/ask/stream` (Server-Sent Events, same request body)
Use `fetch` and read the body stream (not `EventSource`: it can't send a POST body, and a question must not be put in a URL).
Events, in order:
```
event: stage
data: {"stage": "mask|route|retrieve|generate|audit|log", "status": "start|done", "ms": 12.3}

event: result
data: <AuditRecord>

event: error
data: {"message": "..."}
```
Stages a request doesn't reach (e.g. a refused question skips retrieve/generate/audit) are simply not sent.

## `GET /api/log?limit=20&needs_review=false&action=<Action>` → `sample_log_list.json`
Newest first. `reviewed` is true once a review action exists for that row.

## `GET /api/log/{log_id}` → AuditRecord (`sample_record.json`) plus `created_at` and `reviews[]` (`{review_id, created_at, verdict, note, reviewer}`, oldest first)

## `GET /api/reviews` → same shape as `/api/log`, only rows with `review != "none"` and `reviewed == false`

## `POST /api/reviews/{log_id}` → `sample_review_action.json`
Request: `{"verdict": "approve" | "reject", "note": "optional string", "reviewer": "string"}`.
Review actions go in their own **append-only** table. The audit log row itself is never changed.

## `GET /api/metrics` → `sample_metrics.json`
`eval` = the offline evaluation (values are proportions 0–1; `lo`/`hi` = 95% Wilson interval; `by_kind` pairs are
`[caught, total]`). `eval.end_to_end` becomes an object after the full Sentinel-vs-single-model run (Step 5 part 2);
until then it is `null`, so show "coming soon". `live` = counts from the audit log.

## `GET /api/kb` → `sample_kb.json`
Every knowledge-base document version. `family` groups versions of one document (newest first); `version` is the
version id. A rate card covers several products, which are listed as its `sections`.
