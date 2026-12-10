"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/states";
import { ActionBadge, ModelName, ReviewBadge, ToneBadge } from "@/components/audit/badges";
import { recordPath } from "@/lib/record-link";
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
  const router = useRouter();
  const log = useResource(
    (api) => api.log({ limit: LIMIT, needs_review: needsReview, ...(action === "all" ? {} : { action: action as Action }) }),
    `log:${needsReview}:${action}`,
  );
  const rows = log.data?.items ?? [];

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
            {rows.length} {rows.length === 1 ? "row" : "rows"}{rows.length === LIMIT ? ` (newest ${LIMIT})` : ""}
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
                <TableRow key={r.log_id} className="cursor-pointer" onClick={() => router.push(recordPath(r.log_id))}>
                  <TableCell className="font-mono text-xs tabular-nums">{r.log_id}</TableCell>
                  <TableCell className="text-xs whitespace-nowrap text-muted-foreground">{fmtDateTime(r.created_at)}</TableCell>
                  <TableCell className="max-w-md">
                    <Link
                      href={recordPath(r.log_id)}
                      onClick={(e) => e.stopPropagation()}
                      className="line-clamp-2 text-left whitespace-normal hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      aria-label={`Open audit record ${r.log_id}: ${r.question_masked}`}
                    >
                      {r.question_masked}
                    </Link>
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

    </div>
  );
}
