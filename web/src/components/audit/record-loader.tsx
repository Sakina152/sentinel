"use client";

import { History, Lock } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useResource } from "@/hooks/use-resource";
import { ApiError } from "@/lib/api";
import { LoadingState, ErrorState } from "@/components/states";
import type { AuditRecord, ReviewEntry } from "@/lib/types";
import { fmtDateTime } from "@/lib/format";
import { RecordView } from "./record-view";
import { ToneBadge } from "./badges";

export function ReviewHistory({ reviews }: { reviews: ReviewEntry[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <History className="size-4 text-muted-foreground" aria-hidden /> Review history
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="flex items-start gap-2 text-xs text-muted-foreground">
          <Lock className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          Review actions are stored in their own append-only table. The audit log row above is never modified.
        </p>
        {reviews.length === 0 ? (
          <p className="text-sm text-muted-foreground">No review actions yet.</p>
        ) : (
          <ol className="space-y-2">
            {reviews.map((r) => (
              <li key={r.review_id} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 rounded-md border px-3 py-2 text-sm">
                <span className="font-mono text-xs text-muted-foreground">#{r.review_id}</span>
                <ToneBadge tone={r.verdict === "approve" ? "green" : "red"}>
                  {r.verdict === "approve" ? "Approved" : "Rejected"}
                </ToneBadge>
                <span>by <b>{r.reviewer}</b></span>
                <span className="text-xs text-muted-foreground">{fmtDateTime(r.created_at)}</span>
                {r.note && <q className="w-full text-muted-foreground">{r.note}</q>}
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

/** Load one audit-log row and show the full audit view plus its review history. */
export function RecordLoader({
  id,
  version = 0,
  children,
  notFound,
}: {
  id: number;
  /** Bump to reload (e.g. after a review action). */
  version?: number;
  children?: (record: AuditRecord) => React.ReactNode;
  /** Shown instead of the error box when the id does not exist (404). */
  notFound?: React.ReactNode;
}) {
  const { data, error, loading, reload } = useResource((api) => api.record(id), `record:${id}:${version}`);
  if (error && notFound && error instanceof ApiError && error.kind === "not_found") return <>{notFound}</>;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data || (loading && data.log_id !== id)) return <LoadingState label={`Loading log row ${id}…`} />;

  return (
    <div className="space-y-6" aria-busy={loading}>
      {children?.(data)}
      <RecordView key={`record-${data.log_id ?? "none"}`} record={data} />
      <ReviewHistory reviews={data.reviews ?? []} />
    </div>
  );
}
