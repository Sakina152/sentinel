"use client";

import { useState } from "react";
import { Check, CheckCircle2, Loader2, RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/components/providers";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/states";
import { ActionBadge, ReviewBadge } from "@/components/audit/badges";
import { RecordLoader } from "@/components/audit/record-loader";
import { CopyLinkButton, OpenRecordLink } from "@/components/audit/record-actions";
import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { recordPath } from "@/lib/record-link";
import { useResource } from "@/hooks/use-resource";
import { cn } from "@/lib/utils";
import { errorMessage } from "@/lib/api";
import type { ReviewAction, ReviewVerdict } from "@/lib/types";
import { fmtDateTime } from "@/lib/format";

function ReviewForm({ logId, onDone }: { logId: number; onDone: (a: ReviewAction) => void }) {
  const api = useApi();
  const [verdict, setVerdict] = useState<ReviewVerdict | null>(null);
  const [note, setNote] = useState("");
  const [reviewer, setReviewer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<ReviewAction | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!verdict || !reviewer.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const action = await api.review(logId, { verdict, note: note.trim() || undefined, reviewer: reviewer.trim() });
      setDone(action);
      onDone(action);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Card>
        <CardContent className="flex items-start gap-3 text-sm" role="status">
          <CheckCircle2 className="mt-0.5 size-5 text-emerald-600 dark:text-emerald-400" aria-hidden />
          <div>
            <p className="font-medium">
              Review #{done.review_id} recorded: {done.verdict === "approve" ? "approved" : "rejected"} by {done.reviewer} at{" "}
              {fmtDateTime(done.created_at)}.
            </p>
            <p className="text-muted-foreground">
              It was appended to the review table. Log row {done.log_id} itself is unchanged, and it has left the queue.
            </p>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Your review of log row {logId}</CardTitle>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="space-y-4">
          <fieldset>
            <legend className="mb-2 text-sm font-medium">Verdict</legend>
            <div className="flex gap-2" role="radiogroup" aria-label="Verdict">
              {(["approve", "reject"] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  role="radio"
                  aria-checked={verdict === v}
                  onClick={() => setVerdict(v)}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                    verdict === v && v === "approve" && "border-emerald-600 bg-emerald-600 text-white dark:bg-emerald-500 dark:text-emerald-950",
                    verdict === v && v === "reject" && "border-rose-600 bg-rose-600 text-white dark:bg-rose-500 dark:text-rose-950",
                    verdict !== v && "hover:bg-muted",
                  )}
                >
                  {v === "approve" ? <Check className="size-4" aria-hidden /> : <X className="size-4" aria-hidden />}
                  {v === "approve" ? "Approve" : "Reject"}
                </button>
              ))}
            </div>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-[1fr_2fr]">
            <div className="space-y-1.5">
              <Label htmlFor="reviewer">Reviewer name</Label>
              <Input id="reviewer" value={reviewer} onChange={(e) => setReviewer(e.target.value)} required maxLength={80} placeholder="e.g. compliance-officer-1" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="note">Note (optional)</Label>
              <Textarea id="note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} placeholder="Why you approve or reject" />
            </div>
          </div>
          {error && <p role="alert" className="text-sm text-rose-700 dark:text-rose-400">{error}</p>}
          <Button type="submit" disabled={busy || !verdict || !reviewer.trim()}>
            {busy && <Loader2 className="animate-spin" aria-hidden />} Submit review
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export function ReviewPage() {
  const [selected, setSelected] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const queue = useResource((api) => api.reviews(), `reviews:${version}`);
  const items = queue.data?.items ?? [];

  return (
    <div>
      <PageHeader
        title="Reviewer console"
        description="Answers that Sentinel flagged for a human: must-review (high) first, then sampled (low). Open one to see the full audit, then approve or reject it."
      >
        <Button variant="outline" size="sm" onClick={queue.reload} disabled={queue.loading}>
          <RefreshCw className={cn(queue.loading && "animate-spin")} aria-hidden /> Refresh
        </Button>
      </PageHeader>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
        <section aria-label="Review queue" className="space-y-2">
          <h2 className="text-sm font-semibold text-muted-foreground">
            Queue {queue.data ? `(${items.length})` : ""}
          </h2>
          {queue.error ? (
            <ErrorState error={queue.error} onRetry={queue.reload} />
          ) : !queue.data ? (
            <LoadingState label="Loading queue…" />
          ) : items.length === 0 ? (
            <EmptyState title="Queue is empty">Every flagged answer has been reviewed.</EmptyState>
          ) : (
            <ul className="space-y-2">
              {items.map((it) => (
                <li key={it.log_id} className="relative">
                  <button
                    type="button"
                    onClick={() => setSelected(it.log_id)}
                    aria-current={selected === it.log_id ? "true" : undefined}
                    className={cn(
                      "w-full rounded-lg border bg-card px-3 py-2.5 text-left text-sm transition-colors hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                      selected === it.log_id && "border-primary ring-1 ring-primary",
                    )}
                  >
                    <span className="mb-1 flex flex-wrap items-center gap-1.5">
                      <ReviewBadge review={it.review} />
                      <ActionBadge action={it.action} />
                      <span className="ml-auto pr-7 font-mono text-xs text-muted-foreground">#{it.log_id}</span>
                    </span>
                    <span className="line-clamp-2 block">{it.question_masked}</span>
                    <span className="mt-1 block text-xs text-muted-foreground">{fmtDateTime(it.created_at)}</span>
                  </button>
                  <Link
                    href={recordPath(it.log_id)}
                    className="absolute top-2 right-2 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    aria-label={`Open audit record ${it.log_id} on its own page`}
                    title="Open record page"
                  >
                    <ExternalLink className="size-3.5" aria-hidden />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section aria-label="Selected record" className="min-w-0">
          {selected === null ? (
            <EmptyState title="Select an item from the queue">The full audit record and the review form appear here.</EmptyState>
          ) : (
            <RecordLoader id={selected} version={version}>
              {(record) => (
                <>
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <OpenRecordLink id={selected} />
                  <CopyLinkButton id={selected} />
                </div>
                <ReviewForm
                  key={`form-${record.log_id}`}
                  logId={selected}
                  onDone={() => setVersion((v) => v + 1)}
                />
                </>
              )}
            </RecordLoader>
          )}
        </section>
      </div>
    </div>
  );
}
