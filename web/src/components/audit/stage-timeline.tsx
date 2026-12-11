"use client";

import { Check, Circle, Database, FileSearch, Loader2, Route, ScanEye, ShieldCheck, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Stage } from "@/lib/types";
import { fmtMs } from "@/lib/format";

export type StageState = "pending" | "running" | "done" | "skipped";

export const STAGES: { id: Stage; label: string; hint: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: "mask", label: "Hide personal data", hint: "PAN, Aadhaar, phone… masked before any AI sees them", icon: ScanEye },
  { id: "route", label: "Understand", hint: "What is being asked: answer it, hand it to staff, or refuse", icon: Route },
  { id: "retrieve", label: "Find documents", hint: "The bank's rate cards and policies valid on that date", icon: FileSearch },
  { id: "generate", label: "Two AIs answer", hint: "Two different models answer in parallel", icon: Sparkles },
  { id: "audit", label: "Audit", hint: "Recalculate numbers, apply RBI/SEBI rules, check each sentence has a source", icon: ShieldCheck },
  { id: "log", label: "Record", hint: "Saved to a tamper-proof audit log", icon: Database },
];

export type TimelineState = Record<Stage, { state: StageState; ms?: number }>;

export function emptyTimeline(): TimelineState {
  return Object.fromEntries(STAGES.map((s) => [s.id, { state: "pending" }])) as TimelineState;
}

export function StageTimeline({ timeline, finished }: { timeline: TimelineState; finished: boolean }) {
  return (
    <ol className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6" aria-label="Pipeline stages">
      {STAGES.map((s) => {
        const st = timeline[s.id];
        const state: StageState = finished && st.state === "pending" ? "skipped" : st.state;
        const Icon = s.icon;
        return (
          <li
            key={s.id}
            title={s.hint}
            aria-label={`${s.label}: ${state}${st.ms !== undefined ? `, ${fmtMs(st.ms)}` : ""}`}
            className={cn(
              "relative flex items-center gap-2.5 rounded-lg border px-3 py-2 transition-colors",
              state === "running" && "border-primary/60 bg-primary/5",
              state === "done" && "bg-card",
              state === "skipped" && "border-dashed opacity-60",
              state === "pending" && "opacity-70",
            )}
          >
            <span
              className={cn(
                "flex size-7 shrink-0 items-center justify-center rounded-full border",
                state === "done" && "border-emerald-600 bg-emerald-600 text-white dark:border-emerald-500 dark:bg-emerald-500 dark:text-emerald-950",
                state === "running" && "border-primary text-primary",
              )}
              aria-hidden
            >
              {state === "done" ? (
                <Check className="size-4" />
              ) : state === "running" ? (
                <Loader2 className="size-4 animate-spin" />
              ) : state === "skipped" ? (
                <Circle className="size-3" />
              ) : (
                <Icon className="size-3.5" />
              )}
            </span>
            <span className="min-w-0">
              <span className="block text-sm font-medium">{s.label}</span>
              <span className="block font-mono text-xs text-muted-foreground tabular-nums">
                {state === "done" ? fmtMs(st.ms) : state === "running" ? "running…" : state === "skipped" ? "skipped" : "waiting"}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
