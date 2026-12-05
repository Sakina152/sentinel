# Sentinel: Self-Auditing LLM Compliance Engine

Financial institutions can't safely put LLMs in front of customers. One
invented interest rate or a "guaranteed returns" promise is a regulatory breach.

Sentinel answers each customer question with **two independent LLMs in
parallel**. An **audit agent** then checks every fact in both answers against
the institution's own data and the RBI/SEBI rules, and decides whether to
**allow, repair, flag or block** the answer before the customer sees it.

> Work in progress. This README grows as each part is built.

## Status
- [x] Provider-agnostic LLM interface (Gemini, Llama via Groq)
- [x] Concurrent fan-out with per-model timeouts and failure isolation
- [x] Versioned, validated knowledge base for a fictional demo bank (Lumora Bank)
- [ ] Embeddings + hybrid search (Supabase pgvector)
- [ ] PII masking, query router
- [ ] Audit agent (claim extraction, NLI grounding, numeric checks, consistency)
- [ ] Compliance rules engine, decision policy, audit log
- [ ] Evaluation harness
- [ ] Dashboard (chat + live audit trace, reviewer console, metrics)
- [ ] Docker, CI, deployment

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

Try both models live (needs keys):
```bash
.venv/Scripts/python scripts/try_fanout.py "What is a fixed deposit?"
```
