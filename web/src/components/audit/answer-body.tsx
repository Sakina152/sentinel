"use client";

import { ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Audit, GroundingFinding, NumericFinding } from "@/lib/types";
import { humanCode } from "@/lib/format";
import { numericMeta, severityMeta, TONE_CLASSES, verdictHighlight, verdictMeta, VERDICTS } from "@/lib/verdict";
import { ToneBadge } from "./badges";

function score(x: number | null | undefined): string {
  return x === null || x === undefined ? "—" : x.toFixed(2);
}

export function NumericChip({ f }: { f: NumericFinding }) {
  const meta = numericMeta(f.verdict);
  const label =
    f.verdict === "contradicted" && f.expected
      ? `${f.text} ${meta.symbol} expected ${f.expected}`
      : `${f.text} ${meta.symbol} ${meta.label}`;
  return (
    <span
      className={cn(
        "mx-0.5 inline-flex items-center rounded border px-1.5 py-px align-baseline font-mono text-[0.7rem] leading-4 font-medium whitespace-nowrap",
        TONE_CLASSES[meta.tone].badge,
      )}
      title={`${meta.description} Rule: ${f.rule} (${f.kind}).`}
    >
      <span className="sr-only">Number check: </span>
      {label}
    </span>
  );
}

const SWATCH: Record<string, string> = {
  supported: "border-emerald-600 bg-emerald-100 dark:border-emerald-400 dark:bg-emerald-900/60",
  contradicted: "border-rose-600 bg-rose-100 dark:border-rose-400 dark:bg-rose-900/60",
  not_mentioned: "border-dashed border-amber-600 bg-amber-100 dark:border-amber-400 dark:bg-amber-900/60",
  skipped: "border-dotted border-zinc-500 bg-transparent",
};

export function VerdictLegend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Sentence grounding legend">
      {VERDICTS.map((v) => (
        <li key={v} className="flex items-center gap-1.5">
          <span className={cn("inline-block h-3.5 w-6 rounded-sm border-b-2", SWATCH[v])} aria-hidden />
          {verdictMeta(v).label}
        </li>
      ))}
      <li className="flex items-center gap-1.5">
        <span className={cn("rounded border px-1 font-mono text-[0.65rem]", TONE_CLASSES.green.badge)}>7.00% ✓</span>
        number verified
      </li>
      <li className="flex items-center gap-1.5">
        <span className={cn("rounded border px-1 font-mono text-[0.65rem]", TONE_CLASSES.red.badge)}>✗</span>
        number contradicted
      </li>
    </ul>
  );
}

function Sentence({
  text,
  index,
  g,
  numeric,
  onJump,
}: {
  text: string;
  index: number;
  g: GroundingFinding | undefined;
  numeric: NumericFinding[];
  onJump?: (sid: string) => void;
}) {
  const verdict = g?.verdict ?? "skipped";
  const meta = verdictMeta(verdict);
  const sid = g?.source_id ?? null;
  const jump = () => sid && onJump?.(sid);
  return (
    <>
      <Tooltip>
        <TooltipTrigger asChild>
          <span
            role={sid ? "button" : undefined}
            tabIndex={0}
            onClick={jump}
            onKeyDown={(e) => {
              if (sid && (e.key === "Enter" || e.key === " ")) {
                e.preventDefault();
                jump();
              }
            }}
            aria-label={`Sentence ${index + 1}: ${meta.label}${sid ? `, source ${sid}` : ""}. ${text}`}
            className={cn(
              "box-decoration-clone rounded-sm px-0.5 underline decoration-2 underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-ring",
              sid && "cursor-pointer",
              verdictHighlight(verdict),
            )}
          >
            {text}
          </span>
        </TooltipTrigger>
        <TooltipContent side="top" className="max-w-xs flex-col items-start gap-1 text-left">
          <span className="font-semibold">
            Sentence {index + 1}: {meta.label}
          </span>
          <span className="opacity-80">{meta.description}</span>
          {verdict === "skipped" ? (
            <span className="opacity-80">Not scored by NLI.</span>
          ) : (
            <span className="font-mono">
              entailment {score(g?.entailment)} · contradiction {score(g?.contradiction)}
            </span>
          )}
          {sid ? (
            <button
              type="button"
              onClick={jump}
              className="mt-0.5 inline-flex items-center gap-1 underline underline-offset-2"
            >
              Source {sid} <ExternalLink className="size-3" aria-hidden />
            </button>
          ) : (
            <span className="opacity-80">No supporting source</span>
          )}
        </TooltipContent>
      </Tooltip>
      {numeric.map((f, k) => (
        <NumericChip key={k} f={f} />
      ))}{" "}
    </>
  );
}

/** One audited answer: each sentence highlighted by its grounding verdict, plus findings. */
export function AnswerBody({ audit, onJump, compact }: { audit: Audit; onJump?: (sid: string) => void; compact?: boolean }) {
  const floating = audit.numeric.filter((f) => f.sentence_index === null || f.sentence_index >= audit.sentences.length);
  return (
    <div className="space-y-3">
      <p className="text-[0.95rem] leading-8">
        {audit.sentences.length === 0 ? (
          audit.text
        ) : (
          audit.sentences.map((s, i) => (
            <Sentence
              key={i}
              text={s}
              index={i}
              g={audit.grounding.find((g) => g.index === i)}
              numeric={audit.numeric.filter((f) => f.sentence_index === i)}
              onJump={onJump}
            />
          ))
        )}
        {floating.map((f, k) => (
          <NumericChip key={`f${k}`} f={f} />
        ))}
      </p>
      {audit.insufficient && (
        <p className="text-xs text-muted-foreground">The model said the sources were not enough to answer.</p>
      )}
      {!compact && <Findings audit={audit} />}
    </div>
  );
}

export function Findings({ audit }: { audit: Audit }) {
  if (audit.compliance.length === 0 && audit.issues.length === 0) {
    return <p className="text-xs text-muted-foreground">No issues found by any check.</p>;
  }
  return (
    <div className="space-y-3">
      {audit.compliance.length > 0 && (
        <div>
          <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Compliance</h4>
          <ul className="space-y-1.5">
            {audit.compliance.map((c, i) => {
              const sev = severityMeta(c.severity);
              return (
                <li key={i} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
                  <ToneBadge tone={sev.tone} title={sev.description}>{sev.label}</ToneBadge>
                  <span className="font-mono text-xs">{c.rule_id}</span>
                  <span>{c.message}</span>
                  {c.source && (
                    <span className="rounded bg-muted px-1.5 py-px text-xs text-muted-foreground" title="Regulation or policy behind this rule">
                      {c.source}
                    </span>
                  )}
                  {c.evidence && <q className="w-full pl-1 text-xs text-muted-foreground italic">{c.evidence}</q>}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {audit.issues.length > 0 && (
        <div>
          <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            Issues ({audit.issues.length})
          </h4>
          <ul className="space-y-1">
            {audit.issues.map((it, i) => {
              const sev = severityMeta(it.severity);
              return (
                <li key={i} className="flex flex-wrap items-baseline gap-x-2 text-sm">
                  <ToneBadge tone={sev.tone} title={sev.description}>{sev.label}</ToneBadge>
                  <span className="text-xs text-muted-foreground">{it.layer}</span>
                  <span title={it.code}>{humanCode(it.code)}</span>
                  <span className="text-muted-foreground">— {it.message}</span>
                  {it.sentence_index !== null && (
                    <span className="text-xs text-muted-foreground">(sentence {it.sentence_index + 1})</span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
