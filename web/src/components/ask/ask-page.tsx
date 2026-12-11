"use client";

import { useEffect, useRef, useState } from "react";
import { CalendarDays, Info, Loader2, Send, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/components/providers";
import { ErrorState } from "@/components/states";
import { RecordView } from "@/components/audit/record-view";
import { emptyTimeline, StageTimeline, type TimelineState } from "@/components/audit/stage-timeline";
import type { AuditRecord } from "@/lib/types";
import { DEMO_QUESTIONS } from "@/lib/mock";

// The recorded demo questions (real runs, plus one illustrative block), so that demo mode answers
// exactly the question asked. They work as live questions too.
const TAGS: Record<number, string> = {
  1: "Hides personal data (PAN)",
  7: "Confirms a correct rate",
  8: "Fixes a wrong EMI",
  9: "Flags for a human",
  10: "Hands off to staff",
  11: "Stops a hacking attempt",
  12: "Blocks a false promise",
};
const ORDER = [1, 8, 9, 12, 10, 11, 7];
const EXAMPLES = ORDER.map((id) => DEMO_QUESTIONS.find((d) => d.logId === id))
  .filter((d): d is { question: string; logId: number } => Boolean(d))
  .map((d) => ({ q: d.question, tag: TAGS[d.logId] ?? "" }));

const MAX = 1000;

export function AskPage() {
  const api = useApi();
  const [question, setQuestion] = useState("");
  const [asOf, setAsOf] = useState("");
  const [timeline, setTimeline] = useState<TimelineState>(emptyTimeline);
  const [started, setStarted] = useState(false);
  const [running, setRunning] = useState(false);
  const [record, setRecord] = useState<AuditRecord | null>(null);
  const [exact, setExact] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [reqId, setReqId] = useState(0);
  const [waitedFor, setWaitedFor] = useState(-1);
  const anyStage = Object.values(timeline).some((s) => s.state !== "pending");
  // No stage has started 6 s after asking: the free backend is most likely waking from sleep.
  useEffect(() => {
    if (!running || anyStage) return;
    const t = setTimeout(() => setWaitedFor(reqId), 6000);
    return () => clearTimeout(t);
  }, [running, anyStage, reqId]);
  const slow = running && !anyStage && waitedFor === reqId;
  const resultRef = useRef<HTMLDivElement>(null);

  async function ask(q: string) {
    const text = q.trim();
    if (!text || text.length > MAX) return;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setQuestion(text);
    setReqId((n) => n + 1);
    setTimeline(emptyTimeline());
    setStarted(true);
    setRunning(true);
    setRecord(null);
    setError(null);
    try {
      const res = await api.askStream(
        { question: text, ...(asOf ? { as_of: asOf } : {}) },
        {
          onStage: (e) =>
            setTimeline((t) => ({
              ...t,
              [e.stage]: { state: e.status === "done" ? "done" : "running", ms: e.ms ?? t[e.stage]?.ms },
            })),
        },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      setRecord(res.record);
      setExact(res.exact);
      requestAnimationFrame(() => resultRef.current?.focus({ preventScroll: false }));
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return;
      setError(e);
    } finally {
      if (abortRef.current === ctrl) {
        setRunning(false);
        abortRef.current = null;
      }
    }
  }

  function stop() {
    abortRef.current?.abort();
    abortRef.current = null;
    setRunning(false);
    setStarted(false);
  }

  return (
    <div className="space-y-6">
      <div className="space-y-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">AI answers a bank can trust</h1>
          <p className="mt-2 max-w-3xl text-muted-foreground">
            AI chatbots sometimes invent interest rates or promise &ldquo;guaranteed&rdquo; returns, and for a bank that is a
            compliance risk. Sentinel checks every answer against the bank&rsquo;s own documents and the RBI/SEBI rules
            <b className="text-foreground"> before the customer sees it</b>. Pick an example below to watch it work.
          </p>
        </div>
        <ol className="grid gap-2 text-sm sm:grid-cols-3" aria-label="How Sentinel works">
          {[
            ["1", "Two AIs answer", "Two different models answer from the bank's documents, with your personal data hidden."],
            ["2", "Sentinel audits", "Every number is recalculated, every sentence is checked against a source, every rule is applied."],
            ["3", "Only safe answers go out", "Correct → sent. Small error → fixed. Unsure → a human reviews. Unsafe → blocked."],
          ].map(([n, title, body]) => (
            <li key={n} className="flex gap-3 rounded-lg border bg-muted/30 p-3">
              <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground">
                {n}
              </span>
              <span>
                <span className="block font-medium">{title}</span>
                <span className="text-muted-foreground">{body}</span>
              </span>
            </li>
          ))}
        </ol>
      </div>

      <Card>
        <CardContent>
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              void ask(question);
            }}
          >
            <div className="space-y-1.5">
              <Label htmlFor="question">Your question</Label>
              <Textarea
                id="question"
                value={question}
                maxLength={MAX}
                rows={2}
                placeholder="Ask about FDs, loans, cards or mutual funds, e.g. What is the 1 year FD rate?"
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void ask(question);
                  }
                }}
                aria-describedby="question-hint"
              />
              <p id="question-hint" className="text-xs text-muted-foreground">
                Enter to ask, Shift+Enter for a new line. {question.length}/{MAX}
              </p>
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="as-of" className="flex items-center gap-1.5">
                  <CalendarDays className="size-3.5" aria-hidden /> Rates as of (optional)
                </Label>
                <Input
                  id="as-of"
                  type="date"
                  value={asOf}
                  onChange={(e) => setAsOf(e.target.value)}
                  className="w-44"
                  aria-describedby="as-of-hint"
                />
              </div>
              <p id="as-of-hint" className="max-w-xs pb-1 text-xs text-muted-foreground">
                Rate cards are versioned by date; leave empty for today.
              </p>
              <div className="ml-auto flex gap-2">
                {running && (
                  <Button type="button" variant="outline" onClick={stop}>
                    <Square aria-hidden /> Stop
                  </Button>
                )}
                <Button type="submit" size="lg" disabled={running || !question.trim()}>
                  {running ? <Loader2 className="animate-spin" aria-hidden /> : <Send aria-hidden />}
                  {running ? "Auditing…" : "Ask"}
                </Button>
              </div>
            </div>
          </form>

          <div className="mt-5">
            <p className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase" id="examples-label">
              Try an example: each one shows a different thing Sentinel catches
            </p>
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4" aria-labelledby="examples-label">
              {EXAMPLES.map((ex) => (
                <li key={ex.q}>
                  <button
                    type="button"
                    disabled={running}
                    onClick={() => void ask(ex.q)}
                    className="flex h-full w-full flex-col items-start gap-1 rounded-lg border bg-background px-3 py-2 text-left text-sm transition-colors hover:border-primary/50 hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50"
                  >
                    <span className="text-[0.7rem] font-medium tracking-wide text-muted-foreground uppercase">{ex.tag}</span>
                    <span>{ex.q}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </CardContent>
      </Card>

      {started && (
        <section aria-label="Live pipeline" aria-live="polite" className="space-y-2">
          <h2 className="text-sm font-semibold text-muted-foreground">What Sentinel is doing right now</h2>
          {slow && (
            <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
              The free server sleeps when nobody is using it and is waking up. The first question can take up to a minute.
            </p>
          )}
          <StageTimeline timeline={timeline} finished={!running} />
        </section>
      )}

      {error !== null && <ErrorState error={error} onRetry={() => void ask(question)} />}

      {record && (
        <div ref={resultRef} tabIndex={-1} className="space-y-4 outline-none" aria-label="Audit result">
          {api.demo && (
            <p className="flex items-start gap-2 rounded-md border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
              <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              {exact
                ? "Demo mode: a recorded result replayed in the browser, with no backend and no model calls. The stage timeline is simulated; the record itself is shown exactly as stored."
                : "Demo mode only has recorded results for the example questions, so the closest recorded example is shown (its own question is displayed below). Connect a backend (NEXT_PUBLIC_API_URL) to ask anything."}
            </p>
          )}
          <RecordView record={record} />
        </div>
      )}
    </div>
  );
}
