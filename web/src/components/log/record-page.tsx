"use client";

import Link from "next/link";
import { ArrowLeft, FileQuestion } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useMode } from "@/components/providers";
import { RecordLoader } from "@/components/audit/record-loader";
import { CopyLinkButton } from "@/components/audit/record-actions";
import { parseLogId } from "@/lib/record-link";

export function RecordNotFound({ raw }: { raw: string }) {
  const { demo } = useMode();
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed px-6 py-16 text-center" role="alert">
      <FileQuestion className="size-8 text-muted-foreground" aria-hidden />
      <h2 className="text-lg font-semibold">Audit record not found</h2>
      <p className="max-w-md text-sm text-muted-foreground">
        There is no audit-log row <span className="font-mono">{raw}</span>
        {demo ? " in the demo data (demo rows are 1–6; rows asked in demo mode last only until the page is reloaded)." : "."}
      </p>
      <Button asChild variant="outline" size="sm">
        <Link href="/log">Browse the audit log</Link>
      </Button>
    </div>
  );
}

/** /log/[id]: one audit record, shareable by URL. */
export function RecordPage({ rawId }: { rawId: string }) {
  const id = parseLogId(rawId);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link href="/log" className="mb-1 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="size-3.5" aria-hidden /> Audit log
          </Link>
          <h1 className="text-2xl font-semibold tracking-tight">
            Audit record <span className="font-mono">#{id ?? rawId}</span>
          </h1>
        </div>
      </div>
      {id === null ? (
        <RecordNotFound raw={rawId} />
      ) : (
        <RecordLoader id={id} notFound={<RecordNotFound raw={String(id)} />}>
          {() => (
            <div className="-mt-4 flex justify-end">
              <CopyLinkButton id={id} />
            </div>
          )}
        </RecordLoader>
      )}
    </div>
  );
}
