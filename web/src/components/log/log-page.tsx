"use client";

import { useRef, useState } from "react";
import { RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/states";
import { ActionBadge, ModelName, ReviewBadge, ToneBadge } from "@/components/audit/badges";
import { RecordLoader } from "@/components/audit/record-loader";
import { useResource } from "@/hooks/use-resource";
import { cn } from "@/lib/utils";
import type { Action } from "@/lib/types";
import { fmtDateTime } from "@/lib/format";
import { actionMeta } from "@/lib/verdict";

const ACTIONS: Action[] = ["allow", "repair", "flag", "block", "route:redirect", "route:refuse"];
const LIMIT = 100;

export function LogPage() {
  const [action, setAction] = useState<string>("all");
  const [needsReview, setNeedsReview] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const detailRef = useRef<HTMLElement>(null);
  const log = useResource((api) => api.log({ limit: LIMIT, needs_review: needsReview }), `log:${needsReview}`);
  const rows = (log.data?.items ?? []).filter((r) => action === "all" || r.action === action);

  function open(id: number) {
    setSelected(id);
    requestAnimationFrame(() => detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Audit log"
        description="Every question Sentinel answered, newest first. Rows are append-only: they are written once and never edited; reviews are stored separately."
      >
        <Button variant="outline" size="sm" onClick={log.reload} disabled={log.loading}>
          <RefreshCw className={cn(log.loading && "animate-spin")} aria-hidden /> Refresh
        </Button>
      </PageHeader>

      <div className="flex flex-wrap items-center gap-4" role="group" aria-label="Filters">
        <div className="flex items-center gap-2">
          <Label htmlFor="action-filter">Action</Label>
          <Select value={action} onValueChange={setAction}>
            <SelectTrigger id="action-filter" className="w-44">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All actions</SelectItem>
              {ACTIONS.map((a) => (
                <SelectItem key={a} value={a}>{actionMeta(a).label} ({a})</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex items-center gap-2">
          <Switch id="needs-review" checked={needsReview} onCheckedChange={setNeedsReview} />
          <Label htmlFor="needs-review">Needs review only</Label>
        </div>
        {log.data && (
          <span className="text-xs text-muted-foreground" aria-live="polite">
            {rows.length} of {log.data.items.length} rows
          </span>
        )}
      </div>

      {log.error ? (
        <ErrorState error={log.error} onRetry={log.reload} />
      ) : !log.data ? (
        <LoadingState label="Loading audit log…" />
      ) : rows.length === 0 ? (
        <EmptyState title="No rows match these filters">Try another action, or turn off “needs review only”.</EmptyState>
      ) : (
        <div className="rounded-lg border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-14">ID</TableHead>
                <TableHead className="w-40">Time</TableHead>
                <TableHead>Question (masked)</TableHead>
                <TableHead>Decision</TableHead>
                <TableHead>Review</TableHead>
                <TableHead className="hidden lg:table-cell">Model</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r) => (
                <TableRow
                  key={r.log_id}
                  data-state={selected === r.log_id ? "selected" : undefined}
                  className="cursor-pointer"
                  onClick={() => open(r.log_id)}
                >
                  <TableCell className="font-mono text-xs tabular-nums">{r.log_id}</TableCell>
                  <TableCell className="text-xs whitespace-nowrap text-muted-foreground">{fmtDateTime(r.created_at)}</TableCell>
                  <TableCell className="max-w-md">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        open(r.log_id);
                      }}
                      className="line-clamp-2 text-left whitespace-normal hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      aria-label={`Open log row ${r.log_id}: ${r.question_masked}`}
                    >
                      {r.question_masked}
                    </button>
                  </TableCell>
                  <TableCell><ActionBadge action={r.action} /></TableCell>
                  <TableCell>
                    <span className="flex flex-wrap gap-1">
                      <ReviewBadge review={r.review} />
                      {r.reviewed && <ToneBadge tone="green">reviewed</ToneBadge>}
                    </span>
                  </TableCell>
                  <TableCell className="hidden lg:table-cell"><ModelName model={r.chosen_model} /></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {selected !== null && (
        <section ref={detailRef} aria-label={`Log row ${selected}`} className="scroll-mt-20 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Log row {selected}</h2>
            <Button variant="ghost" size="sm" onClick={() => setSelected(null)}>
              <X aria-hidden /> Close
            </Button>
          </div>
          <RecordLoader id={selected} />
        </section>
      )}
    </div>
  );
}
