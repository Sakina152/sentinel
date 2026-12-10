"use client";

import { useState } from "react";
import { FlaskConical, Hourglass, Table2, BarChart3 } from "lucide-react";
import { Bar, BarChart, CartesianGrid, LabelList, Legend, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorState, LoadingState, PageHeader } from "@/components/states";
import { ActionBadge } from "@/components/audit/badges";
import { useResource } from "@/hooks/use-resource";
import type { Action, ByKind, EvalSystem, Metrics, Proportion } from "@/lib/types";
import { fmtMs, fmtPct } from "@/lib/format";

const ACTIONS: Action[] = ["allow", "repair", "flag", "block", "route:redirect", "route:refuse"];

function StatTile({ label, value, sub }: { label: string; value: string; sub?: React.ReactNode }) {
  return (
    <Card className="gap-1 py-4">
      <CardContent className="px-4">
        <p className="text-xs font-medium text-muted-foreground">{label}</p>
        <p className="mt-1 text-3xl font-semibold tracking-tight">{value}</p>
        {sub && <p className="mt-1 text-xs text-muted-foreground">{sub}</p>}
      </CardContent>
    </Card>
  );
}

function ciText(p: Proportion) {
  return `${fmtPct(p.value)} (95% CI ${fmtPct(p.lo, 0)}–${fmtPct(p.hi, 0)}; ${p.k}/${p.n})`;
}

/** Dot-and-whisker plot: one row per system, the dot is the rate, the whisker its 95% Wilson interval. */
function IntervalPlot({ systems, pick, title, better }: {
  systems: EvalSystem[];
  pick: (s: EvalSystem) => Proportion;
  title: string;
  better: "higher" | "lower";
}) {
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  return (
    <figure className="space-y-2">
      <figcaption className="text-sm font-medium">
        {title} <span className="font-normal text-muted-foreground">({better} is better)</span>
      </figcaption>
      <div className="space-y-3">
        {systems.map((s) => {
          const p = pick(s);
          return (
            <div key={s.name} className="grid grid-cols-[minmax(0,9rem)_1fr_4rem] items-center gap-3 sm:grid-cols-[minmax(0,14rem)_1fr_4rem]">
              <span className="text-xs leading-tight">{s.name}</span>
              <div className="relative h-6">
                {ticks.map((t) => (
                  <span key={t} className="absolute inset-y-0 w-px bg-[var(--viz-grid)]" style={{ left: `${t * 100}%` }} aria-hidden />
                ))}
                <span
                  className="absolute top-1/2 h-0.5 -translate-y-1/2 rounded-full bg-[var(--viz-1)]"
                  style={{ left: `${p.lo * 100}%`, width: `${(p.hi - p.lo) * 100}%` }}
                  aria-hidden
                />
                {[p.lo, p.hi].map((x, i) => (
                  <span key={i} className="absolute top-1/2 h-3 w-0.5 -translate-x-1/2 -translate-y-1/2 bg-[var(--viz-1)]" style={{ left: `${x * 100}%` }} aria-hidden />
                ))}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      type="button"
                      className="absolute top-1/2 flex size-6 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      style={{ left: `${p.value * 100}%` }}
                      aria-label={`${s.name}: ${title} ${ciText(p)}`}
                    >
                      <span className="size-3 rounded-full bg-[var(--viz-1)] ring-2 ring-card" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent className="flex-col items-start">
                    <span className="font-semibold">{s.name}</span>
                    <span>{title}: {fmtPct(p.value)}</span>
                    <span>95% CI {fmtPct(p.lo)} – {fmtPct(p.hi)}</span>
                    <span>{p.k} of {p.n}</span>
                  </TooltipContent>
                </Tooltip>
              </div>
              <span className="text-right font-mono text-sm tabular-nums">{fmtPct(p.value)}</span>
            </div>
          );
        })}
        <div className="grid grid-cols-[minmax(0,9rem)_1fr_4rem] gap-3 sm:grid-cols-[minmax(0,14rem)_1fr_4rem]" aria-hidden>
          <span />
          <div className="relative h-4 text-[0.7rem] text-[var(--viz-ink-2)] tabular-nums">
            {ticks.map((t) => (
              <span key={t} className="absolute -translate-x-1/2" style={{ left: `${t * 100}%` }}>{t * 100}%</span>
            ))}
          </div>
          <span />
        </div>
      </div>
    </figure>
  );
}

function SystemsTable({ systems }: { systems: EvalSystem[] }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>System</TableHead>
          <TableHead>Catch rate</TableHead>
          <TableHead>False-positive rate</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {systems.map((s) => (
          <TableRow key={s.name}>
            <TableCell>{s.name}</TableCell>
            <TableCell className="font-mono text-xs">{ciText(s.catch_rate)}</TableCell>
            <TableCell className="font-mono text-xs">{ciText(s.false_positive_rate)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function kindLabel(k: string) {
  return k.replace(/_/g, " ");
}

interface KindRow {
  kind: string;
  before: number;
  after: number;
  raw: ByKind;
}

function KindTooltip({ active, payload }: { active?: boolean; payload?: { payload: KindRow }[] }) {
  if (!active || !payload?.length) return null;
  const r = payload[0].payload.raw;
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md">
      <p className="mb-1 font-semibold">{kindLabel(r.kind)}</p>
      <p><span className="mr-1.5 inline-block size-2 rounded-full bg-[var(--viz-1)]" />Before: {r.before[0]} of {r.before[1]} caught</p>
      <p><span className="mr-1.5 inline-block size-2 rounded-full bg-[var(--viz-2)]" />After: {r.after[0]} of {r.after[1]} caught</p>
    </div>
  );
}

function ByKindChart({ data }: { data: ByKind[] }) {
  const rows: KindRow[] = data.map((d) => ({
    kind: kindLabel(d.kind),
    before: d.before[1] ? (d.before[0] / d.before[1]) * 100 : 0,
    after: d.after[1] ? (d.after[0] / d.after[1]) * 100 : 0,
    raw: d,
  }));
  return (
    <div className="h-[22rem] w-full" role="img" aria-label="Catch rate by planted error kind, before and after the fixes. The same data is available as a table.">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 48, bottom: 4, left: 8 }} barGap={2} barCategoryGap="28%">
          <CartesianGrid horizontal={false} stroke="var(--viz-grid)" />
          <XAxis
            type="number"
            domain={[0, 100]}
            ticks={[0, 25, 50, 75, 100]}
            tickFormatter={(v: number) => `${v}%`}
            stroke="var(--viz-axis)"
            tick={{ fill: "var(--viz-ink-2)", fontSize: 12 }}
          />
          <YAxis type="category" dataKey="kind" width={128} stroke="var(--viz-axis)" tick={{ fill: "var(--viz-ink)", fontSize: 12 }} />
          <RTooltip content={<KindTooltip />} cursor={{ fill: "var(--viz-grid)", opacity: 0.5 }} />
          <Legend
            verticalAlign="top"
            height={28}
            formatter={(v: string) => <span style={{ color: "var(--viz-ink-2)", fontSize: 12 }}>{v}</span>}
          />
          <Bar dataKey="before" name="Before fixes" fill="var(--viz-1)" barSize={10} radius={[0, 4, 4, 0]} isAnimationActive={false}>
            <LabelList dataKey="before" position="right" formatter={(v: unknown) => `${Math.round(Number(v))}%`} style={{ fill: "var(--viz-ink-2)", fontSize: 11 }} />
          </Bar>
          <Bar dataKey="after" name="After fixes" fill="var(--viz-2)" barSize={10} radius={[0, 4, 4, 0]} isAnimationActive={false}>
            <LabelList dataKey="after" position="right" formatter={(v: unknown) => `${Math.round(Number(v))}%`} style={{ fill: "var(--viz-ink)", fontSize: 11 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function ByKindTable({ data }: { data: ByKind[] }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Error kind</TableHead>
          <TableHead>Before (caught / total)</TableHead>
          <TableHead>After (caught / total)</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.map((d) => (
          <TableRow key={d.kind}>
            <TableCell>{kindLabel(d.kind)}</TableCell>
            <TableCell className="font-mono text-xs">{d.before[0]} / {d.before[1]}</TableCell>
            <TableCell className="font-mono text-xs">{d.after[0]} / {d.after[1]}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function ViewToggle({ table, onChange }: { table: boolean; onChange: (t: boolean) => void }) {
  return (
    <Button variant="outline" size="sm" onClick={() => onChange(!table)} aria-pressed={table}>
      {table ? <BarChart3 aria-hidden /> : <Table2 aria-hidden />}
      {table ? "Show chart" : "Show table"}
    </Button>
  );
}

function MetricsBody({ m }: { m: Metrics }) {
  const [sysTable, setSysTable] = useState(false);
  const [kindTable, setKindTable] = useState(false);
  const systems = m.eval.systems;
  const best = systems.find((s) => s.name.toLowerCase().startsWith("sentinel")) ?? systems[systems.length - 1];

  return (
    <div className="space-y-8">
      {best && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatTile label="Planted errors caught (held-out test)" value={fmtPct(best.catch_rate.value)} sub={`${best.catch_rate.k} of ${best.catch_rate.n} · 95% CI ${fmtPct(best.catch_rate.lo, 0)}–${fmtPct(best.catch_rate.hi, 0)}`} />
          <StatTile label="Correct answers wrongly flagged" value={fmtPct(best.false_positive_rate.value)} sub={`${best.false_positive_rate.k} of ${best.false_positive_rate.n} · 95% CI ${fmtPct(best.false_positive_rate.lo, 0)}–${fmtPct(best.false_positive_rate.hi, 0)}`} />
          <StatTile label="Latency p50 (live)" value={fmtMs(m.live.latency_ms.p50)} sub="end to end, per question" />
          <StatTile label="Latency p95 (live)" value={fmtMs(m.live.latency_ms.p95)} sub={`${m.live.total} logged questions`} />
        </div>
      )}

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2 text-base"><FlaskConical className="size-4 text-muted-foreground" aria-hidden /> Offline evaluation</CardTitle>
            <CardDescription>{m.eval.source}. Dots are rates; whiskers are 95% Wilson intervals.</CardDescription>
          </div>
          <ViewToggle table={sysTable} onChange={setSysTable} />
        </CardHeader>
        <CardContent>
          {sysTable ? (
            <SystemsTable systems={systems} />
          ) : (
            <div className="grid gap-8 lg:grid-cols-2">
              <IntervalPlot systems={systems} pick={(s) => s.catch_rate} title="Catch rate" better="higher" />
              <IntervalPlot systems={systems} pick={(s) => s.false_positive_rate} title="False-positive rate" better="lower" />
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="text-base">Caught by error kind: before vs after the fixes</CardTitle>
            <CardDescription>Share of planted errors of each kind that the checks caught (numbers + compliance layers).</CardDescription>
          </div>
          <ViewToggle table={kindTable} onChange={setKindTable} />
        </CardHeader>
        <CardContent>{kindTable ? <ByKindTable data={m.eval.by_kind} /> : <ByKindChart data={m.eval.by_kind} />}</CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base"><Hourglass className="size-4 text-muted-foreground" aria-hidden /> Full Sentinel vs single-model run</CardTitle>
        </CardHeader>
        <CardContent>
          {m.eval.end_to_end === null ? (
            <p className="text-sm text-muted-foreground">Coming soon: the end-to-end comparison of full Sentinel against a single model with no audit has not been run yet.</p>
          ) : (
            <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{JSON.stringify(m.eval.end_to_end, null, 2)}</pre>
          )}
        </CardContent>
      </Card>

      <section aria-labelledby="live-h" className="space-y-3">
        <h2 id="live-h" className="text-lg font-semibold">Live: decisions in the audit log</h2>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-7">
          {ACTIONS.map((a) => (
            <Card key={a} className="gap-1 py-3">
              <CardContent className="space-y-1.5 px-3">
                <ActionBadge action={a} />
                <p className="text-2xl font-semibold tabular-nums">{m.live.by_action[a] ?? 0}</p>
              </CardContent>
            </Card>
          ))}
          <Card className="gap-1 py-3">
            <CardContent className="space-y-1.5 px-3">
              <p className="text-xs font-medium text-muted-foreground">Pending review</p>
              <p className="text-2xl font-semibold tabular-nums">{m.live.pending_review}</p>
            </CardContent>
          </Card>
        </div>
      </section>
    </div>
  );
}

export function MetricsPage() {
  const { data, error, reload } = useResource((api) => api.metrics(), "metrics");
  return (
    <div>
      <PageHeader
        title="Metrics"
        description="How well the audit catches planted errors in correct-looking answers, how often it wrongly flags good answers, and what the live system has decided so far."
      />
      {error ? <ErrorState error={error} onRetry={reload} /> : !data ? <LoadingState label="Loading metrics…" /> : <MetricsBody m={data} />}
    </div>
  );
}
