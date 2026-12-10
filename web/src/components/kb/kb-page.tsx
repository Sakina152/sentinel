"use client";

import { FileText, Landmark } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/states";
import { ToneBadge } from "@/components/audit/badges";
import { useResource } from "@/hooks/use-resource";
import { cn } from "@/lib/utils";
import type { KbDocument } from "@/lib/types";
import { fmtDate } from "@/lib/format";

const DAY = 86_400_000;

function toTime(d: string) {
  return new Date(`${d.slice(0, 10)}T00:00:00Z`).getTime();
}

function datesOf(docs: KbDocument[]) {
  return docs.flatMap((d) => [d.effective_from, d.effective_to].filter((x): x is string => Boolean(x))).map(toTime);
}

/** Start just before the group's first version; end ~4 months after the latest date in the whole KB. */
function axis(docs: KbDocument[], all: KbDocument[]) {
  const start = Math.min(...datesOf(docs)) - 45 * DAY;
  const end = Math.max(...datesOf(all)) + 120 * DAY;
  return { start, end };
}

/** "lumora_bank:fd_rates:FD-2026-04" → "FD-2026-04" */
function shortId(id: string) {
  return id.split(":").pop() ?? id;
}

const TYPE_ORDER: Record<string, number> = { product: 0, product_data: 0, policy: 1, regulation: 2 };
const TYPE_LABEL: Record<string, string> = { product: "product", product_data: "rate card", policy: "bank policy", regulation: "regulation" };

function monthTicks(start: number, end: number): { t: number; label: string }[] {
  const out: { t: number; label: string }[] = [];
  const d = new Date(start);
  d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth() + 1);
  const span = (end - start) / (30 * DAY);
  const step = span > 48 ? 12 : span > 18 ? 6 : span > 8 ? 3 : 1;
  while (d.getTime() < end) {
    if (d.getUTCMonth() % step === 0) {
      out.push({ t: d.getTime(), label: d.toLocaleDateString("en-IN", { month: "short", year: "2-digit", timeZone: "UTC" }) });
    }
    d.setUTCMonth(d.getUTCMonth() + 1);
  }
  return out;
}

function Timeline({ versions, start, end }: { versions: KbDocument[]; start: number; end: number }) {
  const pos = (t: number) => ((t - start) / (end - start)) * 100;
  return (
    <ol className="space-y-2" aria-label="Versions, newest first">
      {versions.map((v) => {
        const from = toTime(v.effective_from);
        const to = v.effective_to ? toTime(v.effective_to) + DAY : end;
        const current = v.effective_to === null;
        return (
          <li key={v.doc_id} className="grid grid-cols-1 gap-1 sm:grid-cols-[13rem_1fr] sm:items-center sm:gap-3">
            <div className="flex items-center gap-2 text-xs">
              <span className="font-mono font-medium whitespace-nowrap" title={v.doc_id}>{v.version ?? shortId(v.doc_id)}</span>
              {current ? <ToneBadge tone="green">in force</ToneBadge> : <ToneBadge tone="grey">superseded</ToneBadge>}
            </div>
            <div className="relative h-7 rounded bg-muted/50">
              <div
                className={cn(
                  "absolute inset-y-1 flex items-center overflow-hidden rounded px-2 text-[0.7rem] font-medium whitespace-nowrap",
                  current ? "bg-[var(--viz-1)] text-white" : "border border-[var(--viz-axis)] bg-card text-foreground",
                  current && "rounded-r-none",
                )}
                style={{ left: `${pos(from)}%`, width: `${Math.max(pos(to) - pos(from), 1)}%` }}
                title={`${v.version ?? shortId(v.doc_id)}: ${fmtDate(v.effective_from)} → ${v.effective_to ? fmtDate(v.effective_to) : "no end date (current)"}`}
              >
                {fmtDate(v.effective_from)} → {v.effective_to ? fmtDate(v.effective_to) : "current"}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function KbPage() {
  const { data, error, reload } = useResource((api) => api.kb(), "kb");
  return (
    <div>
      <PageHeader
        title="Knowledge base"
        description="The versioned rate cards and policies that answers are grounded in. Every retrieved passage carries its document version, and a question's “as of” date picks the version in force on that day."
      />
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : !data ? (
        <LoadingState label="Loading documents…" />
      ) : data.documents.length === 0 ? (
        <EmptyState title="No documents" />
      ) : (
        <KbBody docs={data.documents} institution={data.institution} />
      )}
    </div>
  );
}

function KbBody({ docs, institution }: { docs: KbDocument[]; institution: { name: string; fictional: boolean; regulators: string[] } }) {
  const groups = new Map<string, KbDocument[]>();
  for (const d of docs) {
    const key = d.family ?? d.title;
    groups.set(key, [...(groups.get(key) ?? []), d]);
  }
  // Newest version first, whatever order the API returns.
  for (const v of groups.values()) v.sort((a, b) => b.effective_from.localeCompare(a.effective_from));
  const ordered = [...groups.entries()].sort(([, a], [, b]) => (TYPE_ORDER[a[0].doc_type] ?? 3) - (TYPE_ORDER[b[0].doc_type] ?? 3));

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="flex flex-wrap items-center gap-3 text-sm">
          <Landmark className="size-5 text-muted-foreground" aria-hidden />
          <span className="font-medium">{institution.name}</span>
          {institution.fictional && <ToneBadge tone="amber">fictional institution</ToneBadge>}
          <span className="text-muted-foreground">Regulators: {institution.regulators.join(", ")}</span>
          <span className="text-muted-foreground">· {docs.length} document versions</span>
        </CardContent>
      </Card>

      {ordered.map(([family, versions]) => {
        const title = versions[0].title;
        const { start, end } = axis(versions, docs);
        const ticks = monthTicks(start, end);
        return (
        <Card key={family}>
          <CardHeader>
            <CardTitle className="flex flex-wrap items-center gap-2 text-base">
              <FileText className="size-4 text-muted-foreground" aria-hidden /> {title}
              <ToneBadge tone="grey">{TYPE_LABEL[versions[0].doc_type] ?? versions[0].doc_type}</ToneBadge>
            </CardTitle>
            <CardDescription>
              {versions[0].doc_type === "product_data" ? "Products" : "Sections"}: {[...new Set(versions.flatMap((v) => v.sections))].map((s) => s.replace(/_/g, " ")).join(", ")}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-1">
            <Timeline versions={versions} start={start} end={end} />
            <div className="hidden grid-cols-[13rem_1fr] gap-3 sm:grid" aria-hidden>
              <span />
              <div className="relative h-4 text-[0.7rem] text-muted-foreground">
                {ticks.map((t) => (
                  <span key={t.t} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${((t.t - start) / (end - start)) * 100}%` }}>
                    {t.label}
                  </span>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>
        );
      })}
    </div>
  );
}
