"use client";

import { useState } from "react";
import Link from "next/link";
import { Check, ExternalLink, Link2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { recordPath, recordUrl } from "@/lib/record-link";

export function CopyLinkButton({ id }: { id: number }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  async function copy() {
    const url = recordUrl(id, window.location.origin);
    try {
      await navigator.clipboard.writeText(url);
      setState("copied");
    } catch {
      // Clipboard can be blocked (insecure origin, permissions): show the URL instead.
      window.prompt("Copy this link to the audit record:", url);
      setState("failed");
    }
    setTimeout(() => setState("idle"), 2000);
  }
  return (
    <Button variant="outline" size="sm" onClick={copy} aria-live="polite">
      {state === "copied" ? <Check aria-hidden /> : <Link2 aria-hidden />}
      {state === "copied" ? "Link copied" : "Copy link"}
    </Button>
  );
}

export function OpenRecordLink({ id, label = "Open record page" }: { id: number; label?: string }) {
  return (
    <Button variant="outline" size="sm" asChild>
      <Link href={recordPath(id)}>
        <ExternalLink aria-hidden /> {label}
      </Link>
    </Button>
  );
}
