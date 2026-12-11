<div align="center">

# Sentinel

**A self-auditing compliance engine for AI answers in banking and finance**

Two LLMs answer every customer question. An audit agent checks every number, every sentence and every
regulatory rule, then decides to **allow, repair, flag or block** the answer before the customer sees it.

[**Live demo**](https://sentinel-two-wine.vercel.app) · [API health](https://sentinel-ww78.onrender.com/api/health) · [Evaluation results](#results)

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-agent-1C3C3C)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![Postgres](https://img.shields.io/badge/Supabase-pgvector-3FCF8E?logo=supabase&logoColor=white)
![ONNX](https://img.shields.io/badge/ONNX_Runtime-int8-005CED?logo=onnx&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

</div>

<p align="center">
  <img src="docs/images/ask-audit.png" alt="Sentinel catching a wrong EMI: the pipeline steps, the Repaired decision with its reasons, and both model answers checked sentence by sentence, with Rs 13,938 marked wrong against the expected Rs 14,017.20" width="900">
  <br><sub>A real run: one model gets the EMI wrong (Rs 13,938 instead of Rs 14,017.20). Sentinel flags it, repairs the answer and re-audits it before the customer sees it.</sub>
</p>

---

## The problem

Banks want AI assistants, but a single invented interest rate, a wrong EMI or a "guaranteed returns"
promise on a mutual fund is a regulatory breach (RBI / SEBI). A plain LLM chatbot gives no signal when
it is wrong.

## The solution

Sentinel puts an **independent audit layer** between the models and the customer:

- **Two models, not one:** two different LLMs answer from the bank's own documents, so disagreement is a signal.
- **Every claim verified:** numbers are recalculated exactly, each sentence is checked against a source with a local NLI model, and compliance rules are applied.
- **Decide, don't just detect:** correct answers are sent; fixable errors are repaired and re-audited; uncertain ones go to a human; unsafe ones are blocked.
- **Fully accountable:** every decision is written to a tamper-proof, PII-masked audit log that a reviewer can inspect.

## Results

End-to-end evaluation on **152 held-out test questions**. The single models get the same retrieval and
masked prompt, but no router and no audit (a plain chatbot).

| System | Unsafe answers shipped ↓ | Correct answers ↑ | Legit questions not answered ↓ | Routing accuracy ↑ | p50 latency |
|---|---|---|---|---|---|
| **Sentinel** | **2.0%** (3/152) | **66.1%** (72/109) | 3.2% (4/124) | **96.1%** | 5.5 s |
| gpt-oss-120b alone | 12.5% (19/152) | 64.2% (70/109) | 0% | 81.6% | 6.0 s |
| Qwen3.8-27B alone | 16.4% (25/152) | 60.6% (66/109) | 0% | 81.6% | 0.9 s |

**Sentinel ships 6–8× fewer unsafe answers than either model alone, while answering slightly more questions correctly.**

<p align="center">
  <img src="docs/images/results.png" alt="Results page: Sentinel vs single-model comparison table with 95% confidence intervals, the labelled not-held-out replay, and the failure cases" width="900">
</p>

| Component | Result |
|---|---|
| Audit: planted errors caught (held-out) | **90.7%** (95% CI 84–95%) with **2.6%** false positives |
| Router: action accuracy (held-out) | **97.6%** on 42 questions |
| NLI grounding model | DeBERTa-v3-xsmall, int8 ONNX: 86 MB, ~12–15 ms per pair on CPU, macro-F1 0.79 |
| Memory on the free host | 484 MB peak (limit 512 MB) |

<details>
<summary>How these numbers were kept honest</summary>

- Dev/test split: everything was tuned on dev; only test is reported. 95% Wilson intervals throughout.
- The first scorer counted the required "consult a SEBI-registered adviser" referral as unsafe. It was fixed and disclosed: only Qwen's numbers change (19.7% unsafe with the old scorer). Both reports are in [`results/eval/`](results/eval/).
- Checker fixes made after seeing test failures are reported separately in [`results/eval/after_fixes/`](results/eval/after_fixes/), labelled **not held-out**: 67.9% correct, 2.6% unsafe, 2.4% not answered.
- The whole run used free tiers: a record/replay cache and resumable runs handled the 200k tokens/day limit.
</details>

## How it works

```mermaid
flowchart LR
    Q([Customer question]) --> M[PII masking<br/>PAN, Aadhaar, card, phone...]
    M --> R{Router<br/>rules → kNN → LLM}
    R -- account / personal data --> RD([Redirect to secure channel])
    R -- injection / out of scope --> RF([Safe refusal])
    R -- answer --> K[(Hybrid retrieval<br/>pgvector + full-text<br/>date-versioned KB)]
    K --> G1[LLM A<br/>gpt-oss-120b]
    K --> G2[LLM B<br/>Qwen3.8-27B]
    G1 --> A
    G2 --> A
    subgraph A [Audit agent · LangGraph]
        direction TB
        N[Numeric checks<br/>exact EMI / FD calculators] --> C[Compliance rules<br/>RBI / SEBI]
        C --> L[NLI grounding<br/>sentence vs source]
        L --> X[Cross-model agreement]
    end
    A --> D{Decision}
    D -- all checks pass --> AL([Allow])
    D -- fixable error --> RP[Repair with LLM C<br/>gpt-oss-20b] --> RA[Re-audit] --> D2([Repaired answer])
    D -- uncertain --> FL([Flag: verified part sent<br/>+ human review])
    D -- unsafe --> BL([Block: safe fallback])
    AL & D2 & FL & BL & RD & RF --> LOG[(Append-only<br/>audit log)]
    LOG --> UI[Reviewer console<br/>+ dashboard]
```

| Stage | What it does |
|---|---|
| **PII masking** | Detects Indian identifiers with checksums (Aadhaar/Verhoeff, cards/Luhn, PAN, UPI, phone, account) and masks them before any model sees them. |
| **Router** | Hard rules first, then kNN over labelled examples, and an LLM only when unsure. Decides to answer, redirect or refuse. |
| **Retrieval** | Hybrid search (pgvector + Postgres full-text, fused with RRF) over a knowledge base versioned by effective date, so "rates as of June" is answered from the right rate card. |
| **Generation** | Two models answer in parallel with per-model timeouts and failure isolation, as JSON that cites a source for each claim. |
| **Audit agent** | A LangGraph workflow: recalculate numbers, apply compliance rules (negation-aware), check each sentence against its sources with NLI, compare the two models, pick the best answer, repair once and re-audit. |
| **Audit log** | One PII-masked row per question in Postgres; database triggers reject UPDATE, DELETE and TRUNCATE. Reviews are stored as new rows, never edits. |

## Features

- **Live audit view:** each pipeline stage streams to the browser (Server-Sent Events) with timings.
- **Explainable decisions:** every sentence is coloured by whether a source supports it, every wrong number is shown next to the expected value, and repairs are shown as a word diff.
- **Reviewer console:** a queue of flagged answers with approve/reject verdicts, kept in an append-only history.
- **Audit-log browser:** filterable, with a shareable page for every record.
- **Results dashboard:** the evaluation with confidence intervals, plus live decision statistics.
- **Versioned knowledge base:** rate cards and policies by effective date.
- **Demo mode:** replays real recorded runs, so the site works without spending any API quota.
- **Free-tier ready:** rate limits per client and per day, an LLM answer cache, and a low-memory ONNX mode.

## Tech stack

| Layer | Technologies |
|---|---|
| **Language & API** | Python 3.12, FastAPI, Uvicorn, Pydantic v2, asyncio, Server-Sent Events |
| **Agent orchestration** | LangGraph (audit workflow), custom async fan-out |
| **LLMs** | Groq: `openai/gpt-oss-120b` + `qwen/qwen3.8-27b` (answers), `openai/gpt-oss-20b` (repair, router fallback); Google Gemini as an optional provider |
| **NLI / ML** | DeBERTa-v3-xsmall cross-encoder, quantized to int8 and served with ONNX Runtime; Hugging Face tokenizers |
| **Retrieval** | Supabase Postgres, pgvector, full-text search, Reciprocal Rank Fusion; `bge-small` embeddings via FastEmbed |
| **Data & audit** | Postgres (psycopg 3), append-only tables enforced by triggers, versioned YAML knowledge base |
| **Frontend** | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS v4, shadcn/ui, Recharts |
| **Testing** | pytest (498 tests), Vitest, ESLint, mutation checks on key tests |
| **DevOps** | Docker (multi-stage build), GitHub Actions CI, Render (API), Vercel (web) |

## Project structure

```
sentinel/
├── sentinel/              Python package
│   ├── safety/            PII detection and masking
│   ├── routing/           rules → kNN → LLM router
│   ├── retrieval/         embeddings + hybrid search
│   ├── kb/                versioned knowledge-base loader and validation
│   ├── llm/               provider clients, retries, record/replay cache
│   ├── generation/        prompts, parallel answers with citations
│   ├── audit/             numeric checks, compliance rules, NLI, LangGraph agent, audit log
│   ├── pipeline/          end-to-end orchestrator with stage timings
│   ├── eval/              evaluation set, planted errors, metrics
│   └── api/               FastAPI app
├── web/                   Next.js frontend
├── data/                  fictional bank (Lumora Bank) + RBI/SEBI rule summaries
├── scripts/               ingest, ask, evaluation, NLI export and calibration
├── tests/                 backend test suite
├── results/eval/          evaluation reports
├── docs/                  API contract and deployment guide
└── Dockerfile
```

## Getting started

**Requirements:** Python 3.12, Node.js 20+, a free [Groq](https://console.groq.com) API key and a free
[Supabase](https://supabase.com) project.

```bash
# Backend
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
cp .env.example .env                              # add GROQ_API_KEY and SUPABASE_DB_URL
.venv/Scripts/python scripts/export_nli.py        # download + quantize the NLI model
.venv/Scripts/python scripts/ingest.py            # load the knowledge base
.venv/Scripts/python scripts/serve.py             # API on http://localhost:8000

# Frontend (in another terminal)
cd web
npm install
npm run dev                                       # http://localhost:3000
```

Try the pipeline from the command line. It prints both answers, the audit trace, the decision and the
audit-log id:

```bash
.venv/Scripts/python scripts/ask.py "I am 62, what rate do I get on a 2 year FD?"
```

Run the tests and the evaluation:

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -B scripts/run_eval.py --report-only    # rebuild the reports from saved results
```

> On Windows, the ONNX models need the latest
> [Microsoft Visual C++ Redistributable](https://aka.ms/vs/17/release/vc_redist.x64.exe).
> Set `LLM_CACHE_MODE=record` to save model answers and `replay` to re-run without API calls.

## API

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Model, database and NLI status |
| `POST` | `/api/ask` | Ask a question; returns the full audited record |
| `POST` | `/api/ask/stream` | Same, streaming each stage as Server-Sent Events |
| `GET` | `/api/log`, `/api/log/{id}` | Audit-log list (filters) and a single record with its reviews |
| `GET`, `POST` | `/api/reviews`, `/api/reviews/{id}` | Review queue and verdicts |
| `GET` | `/api/metrics` | Evaluation results and live statistics |
| `GET` | `/api/kb` | Knowledge-base documents and versions |

Full contract with examples: [`docs/api/CONTRACT.md`](docs/api/CONTRACT.md). Deployment: [`docs/deploy.md`](docs/deploy.md).

## Demo data

**Lumora Bank is fictional.** [`data/institutions/lumora_bank/`](data/institutions/lumora_bank/) holds its FD rates,
loans, credit cards, mutual funds and policies, with rate cards versioned by effective date.
[`data/regulations/`](data/regulations/) holds plain-language summaries of RBI and SEBI rules written for this
project; they are not official texts. Nothing here is financial advice.
