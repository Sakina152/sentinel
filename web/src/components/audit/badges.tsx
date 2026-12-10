import { Ban, CheckCircle2, CornerUpRight, Eye, EyeOff, OctagonX, TriangleAlert, Wrench } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Action, Review } from "@/lib/types";
import { actionMeta, reviewMeta, splitModel, TONE_CLASSES, type Tone } from "@/lib/verdict";

const ACTION_ICON: Record<string, React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>> = {
  allow: CheckCircle2,
  repair: Wrench,
  flag: TriangleAlert,
  block: OctagonX,
  "route:redirect": CornerUpRight,
  "route:refuse": Ban,
};

export function ToneBadge({ tone, className, children, title }: { tone: Tone; className?: string; children: React.ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        TONE_CLASSES[tone].badge,
        className,
      )}
    >
      {children}
    </span>
  );
}

export function ActionBadge({ action, size = "sm" }: { action: Action | string; size?: "sm" | "lg" }) {
  const meta = actionMeta(action);
  const Icon = ACTION_ICON[action] ?? CheckCircle2;
  if (size === "lg") {
    return (
      <span
        className={cn(
          "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-base font-semibold tracking-wide uppercase shadow-sm",
          TONE_CLASSES[meta.tone].solid,
        )}
      >
        <Icon className="size-5" aria-hidden />
        {meta.label}
      </span>
    );
  }
  return (
    <ToneBadge tone={meta.tone} title={meta.description}>
      <Icon className="size-3.5" aria-hidden />
      {meta.label}
    </ToneBadge>
  );
}

export function ReviewBadge({ review }: { review: Review | string }) {
  const meta = reviewMeta(review);
  const Icon = review === "none" ? EyeOff : Eye;
  return (
    <ToneBadge tone={meta.tone} title={meta.description}>
      <Icon className="size-3.5" aria-hidden />
      {meta.label}
    </ToneBadge>
  );
}

export function ModelName({ model, className }: { model: string | null | undefined; className?: string }) {
  const { provider, name, repaired } = splitModel(model);
  return (
    <span className={cn("font-mono text-xs", className)}>
      {repaired && <span className="mr-1 rounded bg-sky-100 px-1 font-sans text-sky-800 dark:bg-sky-950 dark:text-sky-300">repair</span>}
      {provider && <span className="text-muted-foreground">{provider}:</span>}
      {name}
    </span>
  );
}
