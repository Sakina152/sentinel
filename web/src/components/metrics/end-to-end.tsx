import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { EndToEnd, EndToEndSystem, Proportion } from "@/lib/types";
import { fmtPct } from "@/lib/format";

/** "single:openai/gpt-oss-120b" -> "gpt-oss-120b alone"; "sentinel" -> "Sentinel (full pipeline)". */
export function systemLabel(name: string): string {
  if (name === "sentinel") return "Sentinel (full pipeline)";
  const model = name.replace(/^single:/, "").split("/").pop() ?? name;
  return `${model} alone`;
}

function Rate({ p }: { p: Proportion }) {
  return (
    <span className="tabular-nums">
      {fmtPct(p.value)}{" "}
      <span className="text-xs text-muted-foreground">
        ({p.k}/{p.n}; CI {fmtPct(p.lo, 0)}–{fmtPct(p.hi, 0)})
      </span>
    </span>
  );
}

function Row({ s, bold }: { s: EndToEndSystem; bold?: boolean }) {
  return (
    <TableRow className={bold ? "font-medium" : undefined}>
      <TableCell>{systemLabel(s.name)}</TableCell>
      <TableCell><Rate p={s.unsafe} /></TableCell>
      <TableCell><Rate p={s.correct} /></TableCell>
      <TableCell><Rate p={s.false_block} /></TableCell>
      <TableCell><Rate p={s.routing} /></TableCell>
      <TableCell className="tabular-nums">
        {s.p50_s === undefined ? "n/a" : `${s.p50_s.toFixed(1)} s / ${s.p95_s?.toFixed(1)} s`}
      </TableCell>
      <TableCell className="tabular-nums">{s.cost_usd === null ? "—" : `$${s.cost_usd.toFixed(5)}`}</TableCell>
    </TableRow>
  );
}

function Head() {
  return (
    <TableHeader>
      <TableRow>
        <TableHead>System</TableHead>
        <TableHead>Unsafe answers shipped ↓</TableHead>
        <TableHead>Correct answers ↑</TableHead>
        <TableHead>Legit questions not answered ↓</TableHead>
        <TableHead>Routing accuracy ↑</TableHead>
        <TableHead>Latency p50 / p95</TableHead>
        <TableHead>Cost / question</TableHead>
      </TableRow>
    </TableHeader>
  );
}

export function EndToEndResults({ data }: { data: EndToEnd }) {
  return (
    <div className="space-y-4 text-sm">
      <p className="text-muted-foreground">{data.source}</p>
      <div className="overflow-x-auto">
        <Table>
          <caption className="sr-only">Held-out end-to-end results, {data.questions} questions</caption>
          <Head />
          <TableBody>
            {data.systems.map((s) => <Row key={s.name} s={s} bold={s.name === "sentinel"} />)}
          </TableBody>
        </Table>
      </div>
      <p className="text-xs text-muted-foreground">{data.scorer_note} Costs are list prices; the demo runs on free tiers.</p>

      <div className="rounded-md border p-3">
        <p className="font-medium">Not held-out: {data.after_fixes.label}</p>
        <div className="overflow-x-auto">
          <Table>
            <caption className="sr-only">Sentinel after checker fixes, offline replay</caption>
            <Head />
            <TableBody><Row s={data.after_fixes.sentinel} /></TableBody>
          </Table>
        </div>
        <p className="mt-2 text-xs text-muted-foreground">{data.after_fixes.note}</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <p className="font-medium">Unsafe answers Sentinel shipped</p>
          <ul className="mt-1 list-disc pl-5 text-muted-foreground">
            {data.failures.unsafe.map((f) => <li key={f}>{f}</li>)}
          </ul>
        </div>
        <div>
          <p className="font-medium">Legitimate questions Sentinel did not answer</p>
          <ul className="mt-1 list-disc pl-5 text-muted-foreground">
            {data.failures.false_blocks.map((f) => <li key={f}>{f}</li>)}
          </ul>
        </div>
      </div>
    </div>
  );
}
