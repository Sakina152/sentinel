# Sentinel: Self-Auditing LLM Compliance Engine

Financial institutions can't safely put LLMs in front of customers. One
invented interest rate or a "guaranteed returns" promise is a regulatory breach.

Sentinel answers each customer question with **two independent LLMs in
parallel**. An **audit agent** then checks every fact in both answers against
the institution's own data and the RBI/SEBI rules, and decides whether to
**allow, repair, flag or block** the answer before the customer sees it.

> Work in progress. This README grows as each part is built.

## Status
- [x] Provider-agnostic LLM interface (Gemini; gpt-oss and Qwen via Groq), with retries for temporary
      errors, a record/replay answer cache (eval re-runs use no API quota) and per-call token usage
- [x] Concurrent fan-out with per-model timeouts and failure isolation
- [x] Versioned, validated knowledge base for a fictional demo bank (Lumora Bank)
- [x] Embeddings (local bge-small) + hybrid search (pgvector + full-text, RRF), date-aware
- [x] PII masking for Indian IDs (PAN, Aadhaar/Verhoeff, cards/Luhn, phone, email, UPI, account)
- [x] Router: hard rules → kNN over labelled examples → LLM fallback only when unsure
      (97.6% action accuracy on 42 held-out questions)
- [x] Parallel generation (gpt-oss-120b + Qwen3.8-27B on Groq; Gemini optional) with JSON answers citing sources per claim
- [x] Pipeline orchestrator with per-stage timings (`scripts/ask.py`)
- [x] Audit, deterministic part: sentence split, Indian-format quantities, 3 exact calculators, context-aware number checks, compliance rules
- [x] Audit, NLI grounding: per-sentence supported / contradicted / not-mentioned with a local
      DeBERTa-v3-xsmall cross-encoder (ONNX, int8: 86 MB, ~12–15 ms per pair on CPU),
      relevance-filtered sources, thresholds chosen by cross-validation (held-out macro-F1 0.79)
- [x] Audit agent (LangGraph): compares the two models, picks the best answer, fixes wording by code,
      repairs real errors once with a third model (gpt-oss-20b) and re-audits → allow / repair / flag / block
- [x] Append-only audit log in Postgres (triggers reject UPDATE / DELETE / TRUNCATE), PII-masked, one row per question
- [x] Evaluation set: 200 hand-written held-out questions (13 categories, 25/75 dev/test), every expected
      fact recomputed from the versioned KB; planted-error generator (7 kinds); metrics with Wilson 95% CIs.
      Audit catches **90.7%** of planted errors on the held-out test split (CI 84–95%) with **2.6%** false positives
      on correct answers (was 73.1% / 15.8% before the round-2 checker fixes)
- [x] End-to-end evaluation on the held-out test split (152 questions, free tiers, answer cache):

      | System | Unsafe answers shipped ↓ | Correct answers ↑ | Legit questions not answered ↓ | Routing ↑ | p50 latency |
      |---|---|---|---|---|---|
      | **Sentinel** | **2.0%** (3/152) | **66.1%** (72/109) | 3.2% (4/124) | **96.1%** | 5.5 s |
      | gpt-oss-120b alone | 12.5% (19/152) | 64.2% (70/109) | 0% | 81.6% | 6.0 s |
      | Qwen3.8-27B alone | 16.4% (25/152) | 60.6% (66/109) | 0% | 81.6% | 0.9 s |

      Single models get the same retrieval and masked prompt, but no router and no audit. Scored with a
      corrected matcher (the first one counted the required "consult a SEBI-registered adviser" as unsafe;
      only Qwen changes: 19.7% unsafe with the old scorer). Full reports in `results/eval/`; an offline
      replay with checker fixes made after the run is in `results/eval/after_fixes/` and is **not** held-out.
- [x] HTTP API (FastAPI, SSE stage streaming, rate limits) and web app (Next.js: chat with live audit
      trace, reviewer console, audit-log browser, metrics, knowledge base; demo mode with real records)
- [x] Dockerfile (fits Render's free 512 MB: 484 MB peak measured), CI (GitHub Actions), deploy guide
- [x] Deployed demo on free tiers: backend on Render (`https://sentinel-ww78.onrender.com/api/health`), web on Vercel (https://sentinel-two-wine.vercel.app)

## Demo data
`data/institutions/lumora_bank/` holds a **fictional** bank's FD rates, loans,
credit cards and mutual funds, plus its policies. Rate cards are versioned by
effective date. `data/regulations/` holds plain-language summaries of RBI and
SEBI rules written for this project. They are not official texts.

## Setup
```bash
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
cp .env.example .env        # then fill in your API keys
.venv/Scripts/python -m pytest
```

Load the knowledge base into Supabase and try a search (needs `SUPABASE_DB_URL`):
```bash
.venv/Scripts/python scripts/ingest.py
.venv/Scripts/python scripts/search.py "can I break my FD early?"
.venv/Scripts/python scripts/search.py "2 year FD rate" --as-of 2026-06-01
```
On Windows the embedding model needs the latest
[Microsoft Visual C++ Redistributable](https://aka.ms/vs/17/release/vc_redist.x64.exe)
(onnxruntime requires `msvcp140.dll` 14.40+).

Prepare the NLI grounding model (downloads the official ONNX file, quantizes it to int8
into `models/nli/`, and prints size / RAM / latency), then re-check the thresholds:
```bash
.venv/Scripts/python scripts/export_nli.py
.venv/Scripts/python scripts/calibrate_nli.py
```

Run a question through the pipeline (needs keys + Supabase). It prints both answers, the audit
trace, the decision, token usage and the audit-log row id:
```bash
.venv/Scripts/python scripts/ask.py "I am 62, what rate do I get on a 2 year FD?"
```
Set `LLM_CACHE_MODE=record` to save model answers under `.cache/llm/`, and `replay` to re-run
without calling the APIs.

Try both models live (needs keys):
```bash
.venv/Scripts/python scripts/try_fanout.py "What is a fixed deposit?"
```
