"use client";

import { ChevronDown } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { Source } from "@/lib/types";
import { fmtDate } from "@/lib/format";

export function sourceElementId(prefix: string, sid: string) {
  return `${prefix}-source-${sid}`;
}

export function SourcesList({
  sources,
  prefix,
  open,
  onOpenChange,
  cited,
}: {
  sources: Source[];
  prefix: string;
  open: Set<string>;
  onOpenChange: (sid: string, open: boolean) => void;
  /** Source ids that some sentence points to. */
  cited: Set<string>;
}) {
  if (sources.length === 0) return <p className="text-sm text-muted-foreground">No sources were retrieved.</p>;
  return (
    <ul className="space-y-2">
      {sources.map((s) => (
        <li key={s.sid}>
          <Collapsible open={open.has(s.sid)} onOpenChange={(o) => onOpenChange(s.sid, o)}>
            <div id={sourceElementId(prefix, s.sid)} tabIndex={-1} className="rounded-lg border bg-card outline-none">
              <CollapsibleTrigger className="group flex w-full items-start gap-3 rounded-lg px-3 py-2.5 text-left hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
                <span className="mt-0.5 rounded bg-primary/10 px-1.5 py-0.5 font-mono text-xs font-semibold text-primary">
                  {s.sid}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium">{s.title}</span>
                  <span className="block text-xs text-muted-foreground">
                    {s.section} · version effective {fmtDate(s.effective_from)} ·{" "}
                    <span className="font-mono">{s.doc_id}</span>
                    {cited.has(s.sid) && <span className="ml-1 font-medium text-foreground">· cited</span>}
                  </span>
                </span>
                <ChevronDown className="mt-1 size-4 shrink-0 transition-transform group-data-[state=open]:rotate-180" aria-hidden />
                <span className="sr-only">Show passage text</span>
              </CollapsibleTrigger>
              <CollapsibleContent>
                <pre className="mx-3 mb-3 overflow-x-auto rounded-md bg-muted/60 p-3 font-sans text-xs leading-relaxed whitespace-pre-wrap">
                  {s.text}
                </pre>
              </CollapsibleContent>
            </div>
          </Collapsible>
        </li>
      ))}
    </ul>
  );
}
