import type { Metadata } from "next";
import Link from "next/link";
import {
  ArrowDown,
  ArrowRight,
  Ban,
  Calculator,
  Database,
  FileSearch,
  Gavel,
  GitCompareArrows,
  Route,
  ScanEye,
  ShieldCheck,
  Sparkles,
  Wrench,
} from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export const metadata: Metadata = { title: "How it works" };

const PIPELINE = [
  { icon: ScanEye, title: "Mask PII", text: "Phone, PAN, Aadhaar, email, account numbers become [PHONE_1]… before any model sees them." },
  { icon: Route, title: "Route", text: "Rules, k-NN and an LLM fallback pick the intent and risk: answer, redirect, or refuse." },
  { icon: FileSearch, title: "Retrieve", text: "Passages from the rate cards and policies in force on the as-of date (versioned)." },
  { icon: Sparkles, title: "Generate ×2", text: "Two different LLMs answer in parallel from the same sources." },
  { icon: ShieldCheck, title: "Audit", text: "Every sentence of both answers goes through four independent checks." },
  { icon: Gavel, title: "Decide", text: "Allow, repair (code fix or repair model, then re-audit), flag a safe partial, or block." },
  { icon: Database, title: "Log", text: "Append-only audit record; reviewers add verdicts in a separate table." },
];

const CHECKS = [
  { icon: Calculator, title: "Exact number checks", text: "Every rate, fee and amount is matched against the rate card for that date, and EMIs, interest and fees are recomputed exactly. 7.00% ✓ or 7.25% ✗ (expected 7.00%)." },
  { icon: Gavel, title: "Compliance rules", text: "Deterministic rules mapped to written sources: SEBI's mutual-fund advertisement code (no guarantees or return predictions, the risk disclaimer), RBI-style fair-practice rules and the bank's communication policy (rates subject to change, no other banks, no PII in output)." },
  { icon: FileSearch, title: "NLI grounding", text: "A natural-language-inference model scores each sentence against the retrieved passages: supported, contradicted or not mentioned. Sentences with amounts are left to the exact checker." },
  { icon: GitCompareArrows, title: "Model agreement", text: "The numbers stated by the two models are compared by kind (percent, money, tenure); a conflict lowers confidence and asks for review." },
];

const DECISIONS = [
  { name: "allow", cls: "bg-emerald-600 text-white", text: "passed every check" },
  { name: "repair", cls: "bg-sky-600 text-white", text: "fixed, then passed the re-check" },
  { name: "flag", cls: "bg-amber-500 text-amber-950", text: "verified sentences only + human review" },
  { name: "block", cls: "bg-rose-600 text-white", text: "safe fallback reply + human review" },
];

const STACK = [
  ["Backend", "Python 3.12, FastAPI, LangGraph workflow, Server-Sent Events"],
  ["Data", "PostgreSQL + pgvector: retrieval index and the append-only audit log"],
  ["Models", "Two free-tier LLMs via Groq (gpt-oss-120b, Qwen) answer; gpt-oss-20b repairs"],
  ["Grounding", "NLI cross-encoder (DeBERTa-v3-xsmall, int8 ONNX) on CPU, no GPU needed"],
  ["Retrieval", "Versioned YAML/Markdown knowledge base, fastembed embeddings + as-of-date filter"],
  ["Frontend", "Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, Recharts, Vitest"],
  ["Ops", "Docker, CI, Vercel (frontend)"],
];

export default function AboutPage() {
  return (
    <div className="space-y-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">How Sentinel works</h1>
        <p className="mt-2 max-w-3xl text-muted-foreground">
          LLMs write fluent answers that can quietly get a rate wrong, promise guaranteed returns, or cite a policy that was
          replaced last month. In a bank that is a compliance incident. Sentinel never trusts a single model: two models
          answer, an audit agent checks every sentence against the bank&apos;s own versioned documents and the regulator&apos;s
          rules, and only then decides what the customer sees, with a full audit trail.
        </p>
      </div>

      <section aria-labelledby="numbers" className="grid gap-4 sm:grid-cols-2">
        <h2 id="numbers" className="sr-only">Key results</h2>
        <Card>
          <CardContent>
            <p className="text-4xl font-semibold tracking-tight">90.7%</p>
            <p className="mt-1 text-sm">of planted errors caught on the held-out test split (98 of 108, 95% CI 84–95%).</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent>
            <p className="text-4xl font-semibold tracking-tight">2.6%</p>
            <p className="mt-1 text-sm">of correct answers wrongly flagged (1 of 38, 95% CI 0–13%).</p>
          </CardContent>
        </Card>
        <p className="text-xs text-muted-foreground sm:col-span-2">
          Numbers + compliance + NLI layers on the planted-error evaluation. Details on the <Link href="/metrics" className="underline underline-offset-2">metrics page</Link>.
        </p>
      </section>

      <section aria-labelledby="pipeline" className="space-y-4">
        <h2 id="pipeline" className="text-xl font-semibold">The pipeline</h2>
        <figure>
          <ol className="flex flex-col items-stretch gap-0 lg:flex-row lg:items-stretch">
            {PIPELINE.map((p, i) => (
              <li key={p.title} className="flex flex-col items-center lg:flex-1 lg:flex-row">
                <div className="w-full rounded-lg border-2 bg-card p-3 lg:h-full">
                  <p className="flex items-center gap-2 text-sm font-semibold">
                    <span className="flex size-6 items-center justify-center rounded-full bg-primary text-xs text-primary-foreground">{i + 1}</span>
                    <p.icon className="size-4 text-muted-foreground" aria-hidden />
                    {p.title}
                  </p>
                  <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">{p.text}</p>
                </div>
                {i < PIPELINE.length - 1 && (
                  <>
                    <ArrowDown className="my-1 size-5 shrink-0 text-muted-foreground lg:hidden" aria-hidden />
                    <ArrowRight className="mx-1 hidden size-5 shrink-0 text-muted-foreground lg:block" aria-hidden />
                  </>
                )}
              </li>
            ))}
          </ol>
          <figcaption className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <Ban className="size-3.5" aria-hidden />
            Branch at step 2: account questions are redirected to net banking and prohibited requests (tips, guarantees,
            prompt injection) get a fixed safe reply. No model is called, and the decision is still logged.
          </figcaption>
        </figure>
        <div className="flex flex-wrap gap-2" aria-label="Possible decisions">
          {DECISIONS.map((d) => (
            <span key={d.name} className="inline-flex items-center gap-2 rounded-lg border bg-card py-1 pr-3 pl-1 text-sm">
              <span className={`rounded-md px-2 py-0.5 text-xs font-semibold uppercase ${d.cls}`}>{d.name}</span>
              {d.text}
            </span>
          ))}
        </div>
      </section>

      <section aria-labelledby="checks" className="space-y-4">
        <h2 id="checks" className="text-xl font-semibold">The four checks</h2>
        <div className="grid gap-4 md:grid-cols-2">
          {CHECKS.map((c) => (
            <Card key={c.title}>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <c.icon className="size-4 text-muted-foreground" aria-hidden /> {c.title}
                </CardTitle>
                <CardDescription className="leading-relaxed">{c.text}</CardDescription>
              </CardHeader>
            </Card>
          ))}
        </div>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Wrench className="size-4 text-muted-foreground" aria-hidden /> Repair, then re-audit
            </CardTitle>
            <CardDescription className="leading-relaxed">
              Missing standard sentences (the SEBI disclaimer, “rates are subject to change”, an adviser referral) are
              appended by code. Anything else goes once to a separate repair model with the exact findings, and the repaired
              text is audited again from scratch. If it still fails, Sentinel sends only the verified sentences (flag) or a
              fallback (block) and queues it for a human.
            </CardDescription>
          </CardHeader>
        </Card>
      </section>

      <section aria-labelledby="stack" className="space-y-3">
        <h2 id="stack" className="text-xl font-semibold">Tech stack</h2>
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[8rem_1fr]">
          {STACK.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="font-medium">{k}</dt>
              <dd className="text-muted-foreground">{v}</dd>
            </div>
          ))}
        </dl>
        <p className="text-xs text-muted-foreground">
          Everything runs on free tiers and open-source tools. Lumora Bank, its products and rates are fictional.
        </p>
      </section>
    </div>
  );
}
