# Sentinel web

The frontend for Sentinel, a self-auditing LLM compliance engine. A customer question is PII-masked,
routed, answered by two LLMs, audited sentence by sentence (exact numbers, RBI/SEBI rules, NLI
grounding, model agreement) and allowed, repaired, flagged or blocked. The demo institution,
**Lumora Bank, is fictional**.

Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui + Recharts. Tests use Vitest.

## Pages

| Route | What it shows |
|---|---|
| `/` | Ask a question and watch the pipeline stream live (mask, route, retrieve, generate, audit, log). The result shows the decision and review level, the reasons, both model answers highlighted sentence by sentence, number and compliance findings, the repair diff, model agreement and the versioned sources. |
| `/review` | Reviewer console: the review queue (must-review first), the full audit of an item, and approve/reject with a note. Review actions are append-only, so the log row never changes. |
| `/log` | The audit log with action (server-side `?action=`) and needs-review filters. Each row links to its record page. |
| `/log/[id]` | One audit record by URL (shareable, with a copy-link button): the full audit view and its review history. Unknown or invalid ids show a "not found" state. In demo mode the ids are 1 and 7–12. |
| `/metrics` | Offline eval (catch rate and false-positive rate with 95% intervals, catches by error kind before vs after the fixes) and live counts and latency. |
| `/kb` | Knowledge-base document versions on a timeline, grouped by document `family`. |
| `/about` | How the pipeline works, the four checks, the key numbers and the tech stack. |

## Run locally

Requires Node 22+.

```bash
cd web
npm install
npm run dev            # http://localhost:3000
```

With no environment set, the app runs in **demo mode**. It replays recorded audit records in the
browser, with a simulated stage timeline, so no backend is needed. The example questions are those
of the recorded records. Audit-log rows 1 and 7–11 are **real pipeline runs** (allow, repair, flag,
redirect, refuse; rows 7–11 replay eval questions from the recorded-answer cache). The "block"
example (row 12) is **illustrative**: it is hand-built in the real record format, because the
evaluation produced no genuine block. The UI labels each record's provenance in demo mode.

To use the real backend, start it from the repo root
(`.venv/Scripts/python -B scripts/serve.py --port 8000`). Then create `web/.env.local`:

```bash
NEXT_PUBLIC_API_URL=http://localhost:8000
```

When a backend URL is set, the header's **Demo mode** switch flips between live and recorded data.
The choice is saved in localStorage. If the backend is down, error states offer to switch to demo
mode. A 429 (free-tier quota) shows the backend's message.

## Environment

| Variable | Meaning |
|---|---|
| `NEXT_PUBLIC_API_URL` | Base URL of the Sentinel FastAPI backend, without a trailing slash. Empty means demo mode only. It is inlined at build time, so rebuild after changing it. |

The frontend needs no API keys.

## Checks

```bash
npm run lint        # ESLint
npm run typecheck   # next typegen && tsc --noEmit (route types are generated, so this works on a fresh clone)
npm test            # Vitest: SSE parser, verdict/colour mapping, API client, mocks, diff
npm run build       # production build
```

## Deploy to Vercel (free tier)

1. Import the GitHub repository in Vercel.
2. Set **Root Directory** to `web`. The framework preset is detected as Next.js.
3. Optionally add `NEXT_PUBLIC_API_URL` (the public backend URL). The backend must allow the Vercel
   origin in its CORS settings. Leave it empty to deploy the demo-mode site.
4. Deploy. Each later push to the default branch redeploys.

## Code map

- `src/lib/types.ts`: TypeScript types for the API contract (`docs/api/CONTRACT.md`)
- `src/lib/api.ts`: the client. One `SentinelApi` interface with an HTTP version and a demo version.
- `src/lib/sse.ts`: an incremental Server-Sent Events parser for `fetch` body streams. `POST /api/ask/stream` cannot use `EventSource`.
- `src/lib/mock.ts`, `src/mocks/`: demo-mode data and an in-memory log and review table
- `src/lib/verdict.ts`: one place that maps decisions, verdicts and severities to labels and colours
- `src/components/audit/`: the audit view shared by the chat, review and log pages
