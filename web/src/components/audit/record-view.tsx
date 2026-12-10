"use client";

import { useCallback, useId, useMemo, useState } from "react";
import { AlertTriangle, ArrowRightLeft, Equal, GitCompareArrows, ShieldAlert, Sparkles, Star, UserRoundCheck } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { Audit, AuditRecord, Candidate, TraceStep } from "@/lib/types";
import { wordDiff } from "@/lib/diff";
import { fmtDate, fmtDateTime, fmtInt, fmtMs, humanCode } from "@/lib/format";
import { actionMeta, describePii, isRouted, TONE_CLASSES } from "@/lib/verdict";
import { AnswerBody, VerdictLegend } from "./answer-body";
import { ActionBadge, ModelName, ReviewBadge, ToneBadge } from "./badges";
import { SourcesList, sourceElementId } from "./sources";
import { useMode } from "@/components/providers";

/** The model whose answer was chosen (before any repair). chosen_model may be "repair:<model>". */
export function baseChosenModel(record: AuditRecord): string | null {
  const compare = record.detail.trace.find((t) => t.step === "compare");
  if (compare && typeof compare.chosen === "string") return compare.chosen;
  const cm = record.chosen_model;
  if (!cm) return null;
  return cm.startsWith("repair:") ? null : cm;
}

function Section({ title, description, icon: Icon, children, className }: {
  title: string;
  description?: React.ReactNode;
  icon?: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          {Icon && <Icon className="size-4 text-muted-foreground" aria-hidden />}
          {title}
        </CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

export function FinalAnswer({ record }: { record: AuditRecord }) {
  const meta = actionMeta(record.action);
  const pii = describePii(record.pii_found);
  const piiCount = Object.values(record.pii_found ?? {}).reduce((a, b) => a + b, 0);
  return (
    <Card className={cn("border-2", TONE_CLASSES[meta.tone].border)}>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <ActionBadge action={record.action} size="lg" />
          <ReviewBadge review={record.review} />
          <span className="text-sm text-muted-foreground">{meta.description}</span>
        </div>
        <div>
          <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Question (as the models saw it)</p>
          <p className="font-mono text-sm">{record.question_masked}</p>
        </div>
        {pii && (
          <p className="flex items-center gap-2 rounded-md border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200">
            <ShieldAlert className="size-4 shrink-0" aria-hidden />
            {pii} {piiCount === 1 ? "was" : "were"} masked before any model saw {piiCount === 1 ? "it" : "them"}.
          </p>
        )}
        <div>
          <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">What the customer receives</p>
          <blockquote className={cn("rounded-lg border-l-4 px-4 py-3 text-[0.95rem] leading-7", TONE_CLASSES[meta.tone].border, TONE_CLASSES[meta.tone].bg)}>
            {record.final_text}
          </blockquote>
        </div>
        <dl className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
          {record.chosen_model && (
            <div className="flex gap-1"><dt>Based on</dt><dd><ModelName model={record.chosen_model} className="text-foreground" /></dd></div>
          )}
          <div className="flex gap-1"><dt>Log row</dt><dd className="font-mono text-foreground">{record.log_id ?? "not written"}</dd></div>
          {record.as_of && <div className="flex gap-1"><dt>Rates as of</dt><dd className="text-foreground">{fmtDate(record.as_of)}</dd></div>}
          {record.created_at && <div className="flex gap-1"><dt>Logged</dt><dd className="text-foreground">{fmtDateTime(record.created_at)}</dd></div>}
          <div className="flex gap-1"><dt>Route</dt><dd className="text-foreground">{record.route.intent} · risk {record.route.risk} · via {record.route.method}</dd></div>
        </dl>
        {record.log_id === null && (
          <p className="flex items-center gap-2 text-sm text-rose-700 dark:text-rose-400">
            <AlertTriangle className="size-4" aria-hidden /> Audit log write failed{record.log_error ? `: ${record.log_error}` : ""}.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function traceSummary(step: TraceStep): string {
  const parts: string[] = [];
  for (const [k, v] of Object.entries(step)) {
    if (k === "step" || k === "ms" || v === null || v === undefined) continue;
    if (Array.isArray(v)) parts.push(`${k}: ${v.length ? v.join(", ") : "none"}`);
    else if (typeof v === "object") {
      const inner = Object.entries(v as Record<string, unknown>)
        .map(([m, c]) => {
          const counts = c && typeof c === "object" ? Object.entries(c as Record<string, number>).map(([s, n]) => `${n} ${s}`).join(", ") : String(c);
          return `${m.split(":").pop()}: ${counts || "clean"}`;
        })
        .join("; ");
      parts.push(`${k}: ${inner}`);
    } else parts.push(`${k}: ${String(v)}`);
  }
  return parts.join(" · ");
}

export function WhyPanel({ record }: { record: AuditRecord }) {
  const d = record.detail;
  return (
    <Section title="Why this decision" icon={GitCompareArrows}>
      <div className="space-y-4 text-sm">
        <div>
          <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Reasons</h4>
          {d.decision?.reasons.length ? (
            <ul className="list-disc space-y-0.5 pl-5">
              {d.decision.reasons.map((r, i) => <li key={i}>{r}</li>)}
            </ul>
          ) : (
            <p className="text-muted-foreground">No reasons recorded.</p>
          )}
        </div>
        <div>
          <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Fixes applied by code</h4>
          {d.decision?.fixes_applied.length ? (
            <div className="flex flex-wrap gap-1.5">
              {d.decision.fixes_applied.map((f) => (
                <ToneBadge key={f} tone="blue" title={f}>{humanCode(f)}</ToneBadge>
              ))}
            </div>
          ) : (
            <p className="text-muted-foreground">None.</p>
          )}
        </div>
        {d.trace.length > 0 && (
          <div>
            <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Workflow trace</h4>
            <ol className="space-y-1.5">
              {d.trace.map((t, i) => (
                <li key={i} className="flex gap-3">
                  <span className="w-5 shrink-0 text-right font-mono text-xs text-muted-foreground">{i + 1}.</span>
                  <span className="w-24 shrink-0 font-mono text-xs font-semibold">{t.step}</span>
                  <span className="w-16 shrink-0 text-right font-mono text-xs text-muted-foreground tabular-nums">{fmtMs(t.ms)}</span>
                  <span className="min-w-0 text-xs break-words text-muted-foreground">{traceSummary(t)}</span>
                </li>
              ))}
            </ol>
          </div>
        )}
        {Object.keys(record.timings_ms).length > 0 && (
          <div>
            <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Stage timings</h4>
            <p className="font-mono text-xs text-muted-foreground">
              {Object.entries(record.timings_ms).map(([k, v]) => `${k} ${fmtMs(v)}`).join(" · ")}
            </p>
          </div>
        )}
      </div>
    </Section>
  );
}

function CandidateMeta({ c }: { c: Candidate }) {
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-3">
      <div><dt className="text-muted-foreground">Latency</dt><dd className="font-mono tabular-nums">{fmtMs(c.latency_ms)}</dd></div>
      <div><dt className="text-muted-foreground">Tokens in / out</dt><dd className="font-mono tabular-nums">{fmtInt(c.usage?.input_tokens)} / {fmtInt(c.usage?.output_tokens)}</dd></div>
      <div><dt className="text-muted-foreground">Reasoning tokens</dt><dd className="font-mono tabular-nums">{fmtInt(c.usage?.reasoning_tokens)}</dd></div>
      <div><dt className="text-muted-foreground">Model version</dt><dd className="font-mono break-all">{c.model_version ?? "—"}</dd></div>
      <div><dt className="text-muted-foreground">Cached</dt><dd>{c.cached ? "yes" : "no"}</dd></div>
      <div><dt className="text-muted-foreground">Status</dt><dd>{c.status}</dd></div>
    </dl>
  );
}

function CandidateCard({ c, audit, chosen, onJump }: { c: Candidate; audit?: Audit; chosen: boolean; onJump: (sid: string) => void }) {
  return (
    <Card className={cn(chosen && "ring-2 ring-primary/60")}>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <Sparkles className="size-4 text-muted-foreground" aria-hidden />
          <ModelName model={c.model} className="text-sm" />
          {chosen && (
            <span className="inline-flex items-center gap-1 rounded-full bg-primary px-2 py-0.5 text-xs font-medium text-primary-foreground">
              <Star className="size-3" aria-hidden /> Chosen
            </span>
          )}
          {c.status !== "ok" && <ToneBadge tone="red">{c.status}</ToneBadge>}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {c.status !== "ok" ? (
          <p className="text-sm text-rose-700 dark:text-rose-400">{c.error ?? "No answer."}</p>
        ) : audit ? (
          <AnswerBody audit={audit} onJump={onJump} />
        ) : (
          <p className="text-sm">{c.text}</p>
        )}
        <CandidateMeta c={c} />
      </CardContent>
    </Card>
  );
}

function DiffView({ before, after }: { before: string; after: string }) {
  const parts = useMemo(() => wordDiff(before, after), [before, after]);
  return (
    <p className="rounded-lg border bg-muted/30 p-3 text-sm leading-7" aria-label="Changes from the original answer to the repaired answer">
      {parts.map((p, i) =>
        p.type === "same" ? (
          <span key={i}>{p.text}</span>
        ) : p.type === "removed" ? (
          <del key={i} className="rounded-sm bg-rose-100 text-rose-900 decoration-rose-600 dark:bg-rose-950/60 dark:text-rose-200">
            <span className="sr-only">removed: </span>{p.text}
          </del>
        ) : (
          <ins key={i} className="rounded-sm bg-emerald-100 text-emerald-900 no-underline dark:bg-emerald-950/60 dark:text-emerald-200">
            <span className="sr-only">added: </span>{p.text}
          </ins>
        ),
      )}
    </p>
  );
}

function RepairPanel({ record, onJump }: { record: AuditRecord; onJump: (sid: string) => void }) {
  const { repair, repaired, audits } = record.detail;
  if (!repair) return null;
  const base = baseChosenModel(record);
  const original = audits.find((a) => a.model === base) ?? audits[0];
  return (
    <Section
      title="Repair"
      icon={ArrowRightLeft}
      description={
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>Repair model <ModelName model={repair.model} className="text-foreground" /></span>
          <span>latency <span className="font-mono">{fmtMs(repair.latency_ms)}</span></span>
          {repair.usage && <span>tokens {fmtInt(repair.usage.input_tokens)} / {fmtInt(repair.usage.output_tokens)} (reasoning {fmtInt(repair.usage.reasoning_tokens)})</span>}
        </span>
      }
    >
      {repair.error ? (
        <p className="flex items-start gap-2 text-sm text-rose-700 dark:text-rose-400">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          Repair failed: {repair.error}
        </p>
      ) : repaired && original ? (
        <div className="space-y-4">
          <div>
            <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Original → repaired (word diff)</h4>
            <DiffView before={original.text} after={repaired.text} />
          </div>
          <div>
            <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Re-audit of the repaired text</h4>
            <AnswerBody audit={repaired} onJump={onJump} />
          </div>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">No repaired text was produced.</p>
      )}
    </Section>
  );
}

function ConsistencyPanel({ record }: { record: AuditRecord }) {
  const c = record.detail.consistency;
  if (!c) return null;
  return (
    <Section
      title="Do the two models agree?"
      icon={Equal}
      description="Numbers of each kind stated by both models are compared."
    >
      {!c.compared ? (
        <p className="text-sm text-muted-foreground">Not compared: only one model returned a usable answer, so there is no cross-check.</p>
      ) : (
        <div className="space-y-2 text-sm">
          <p className="flex items-center gap-2">
            {c.conflict.length === 0 ? (
              <ToneBadge tone="green">Agree</ToneBadge>
            ) : (
              <ToneBadge tone="amber">Conflict</ToneBadge>
            )}
            {c.conflict.length === 0
              ? "Both models state the same numbers."
              : `The models disagree on: ${c.conflict.join(", ")}.`}
          </p>
          <dl className="grid grid-cols-3 gap-2 text-xs">
            <div><dt className="text-muted-foreground">Agree</dt><dd>{c.agree.join(", ") || "—"}</dd></div>
            <div><dt className="text-muted-foreground">Conflict</dt><dd>{c.conflict.join(", ") || "—"}</dd></div>
            <div><dt className="text-muted-foreground">Only one model</dt><dd>{c.only_one.join(", ") || "—"}</dd></div>
          </dl>
        </div>
      )}
    </Section>
  );
}

/** Demo mode only: where a replayed record came from (real run or illustrative). */
export function Provenance({ record }: { record: AuditRecord }) {
  const { demo } = useMode();
  const p = record.demo;
  if (!demo || !p) return null;
  return (
    <p className="text-xs text-muted-foreground" data-testid="provenance">
      {p.kind === "real" ? (
        <>
          Real run · audit-log row {p.row}
          {p.eval_item && <> · eval item <span className="font-mono">{p.eval_item}</span></>}
          {p.replayed_from_cache && " · model answers replayed from the recorded-answer cache"}
        </>
      ) : (
        <>Illustrative · hand-built in the real record format (the evaluation produced no genuine block to show)</>
      )}
    </p>
  );
}

/** The full audit view of one record. Used by the chat page, the review console and the log browser. */
export function RecordView({ record }: { record: AuditRecord }) {
  const prefix = useId().replace(/:/g, "");
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const d = record.detail;
  const routed = isRouted(record.action);
  const chosen = baseChosenModel(record);

  const onOpenChange = useCallback((sid: string, o: boolean) => {
    setOpen((prev) => {
      const next = new Set(prev);
      if (o) next.add(sid);
      else next.delete(sid);
      return next;
    });
  }, []);

  const jump = useCallback(
    (sid: string) => {
      onOpenChange(sid, true);
      requestAnimationFrame(() => {
        const el = document.getElementById(sourceElementId(prefix, sid));
        if (!el) return;
        const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        el.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
        el.focus({ preventScroll: true });
        el.classList.remove("source-flash");
        void el.offsetWidth; // restart the animation
        el.classList.add("source-flash");
      });
    },
    [onOpenChange, prefix],
  );

  const cited = useMemo(() => {
    const s = new Set<string>();
    for (const a of [...d.audits, ...(d.repaired ? [d.repaired] : [])])
      for (const g of a.grounding) if (g.source_id) s.add(g.source_id);
    return s;
  }, [d.audits, d.repaired]);

  return (
    <div className="space-y-6">
      <Provenance record={record} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <FinalAnswer record={record} />
        <WhyPanel record={record} />
      </div>

      {routed ? (
        <Card>
          <CardContent className="flex items-center gap-2 text-sm text-muted-foreground">
            <UserRoundCheck className="size-4" aria-hidden />
            The router answered with a fixed reply, so no model was called and there is nothing to audit.
          </CardContent>
        </Card>
      ) : (
        <>
          {d.candidates.length > 0 && (
            <section aria-labelledby={`${prefix}-models`} className="space-y-3">
              <div className="flex flex-wrap items-end justify-between gap-2">
                <h2 id={`${prefix}-models`} className="text-lg font-semibold">Both model answers, sentence by sentence</h2>
                <VerdictLegend />
              </div>
              <p className="text-xs text-muted-foreground">Hover or focus a sentence for its NLI scores; click it to jump to its source.</p>
              <div className="grid gap-4 md:grid-cols-2">
                {d.candidates.map((c) => (
                  <CandidateCard
                    key={c.model}
                    c={c}
                    audit={d.audits.find((a) => a.model === c.model)}
                    chosen={c.model === chosen}
                    onJump={jump}
                  />
                ))}
              </div>
            </section>
          )}
          <div className="grid gap-6 lg:grid-cols-2">
            <RepairPanel record={record} onJump={jump} />
            <ConsistencyPanel record={record} />
          </div>
          <section aria-labelledby={`${prefix}-sources`} className="space-y-3">
            <h2 id={`${prefix}-sources`} className="text-lg font-semibold">Sources ({d.sources.length})</h2>
            <SourcesList sources={d.sources} prefix={prefix} open={open} onOpenChange={onOpenChange} cited={cited} />
          </section>
        </>
      )}
    </div>
  );
}
