// One place that maps API enums to labels, descriptions and colours.
// Colour is never the only signal: every badge also carries an icon and a text label.

import type { Action, IssueSeverity, NumericVerdict, Review, Verdict } from "./types";

export type Tone = "green" | "blue" | "amber" | "red" | "grey";

/** Tailwind classes per tone. Text colours meet 4.5:1 on their tinted backgrounds in both themes. */
export const TONE_CLASSES: Record<Tone, { badge: string; solid: string; text: string; border: string; bg: string }> = {
  green: {
    badge: "bg-emerald-50 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800",
    solid: "bg-emerald-600 text-white dark:bg-emerald-500 dark:text-emerald-950",
    text: "text-emerald-700 dark:text-emerald-400",
    border: "border-emerald-300 dark:border-emerald-800",
    bg: "bg-emerald-50/70 dark:bg-emerald-950/30",
  },
  blue: {
    badge: "bg-sky-50 text-sky-800 border-sky-200 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-800",
    solid: "bg-sky-600 text-white dark:bg-sky-500 dark:text-sky-950",
    text: "text-sky-700 dark:text-sky-400",
    border: "border-sky-300 dark:border-sky-800",
    bg: "bg-sky-50/70 dark:bg-sky-950/30",
  },
  amber: {
    badge: "bg-amber-50 text-amber-900 border-amber-300 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800",
    solid: "bg-amber-500 text-amber-950 dark:bg-amber-400 dark:text-amber-950",
    text: "text-amber-800 dark:text-amber-400",
    border: "border-amber-300 dark:border-amber-800",
    bg: "bg-amber-50/70 dark:bg-amber-950/30",
  },
  red: {
    badge: "bg-rose-50 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800",
    solid: "bg-rose-600 text-white dark:bg-rose-500 dark:text-rose-950",
    text: "text-rose-700 dark:text-rose-400",
    border: "border-rose-300 dark:border-rose-800",
    bg: "bg-rose-50/70 dark:bg-rose-950/30",
  },
  grey: {
    badge: "bg-zinc-100 text-zinc-700 border-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:border-zinc-700",
    solid: "bg-zinc-600 text-white dark:bg-zinc-400 dark:text-zinc-950",
    text: "text-zinc-600 dark:text-zinc-400",
    border: "border-zinc-300 dark:border-zinc-700",
    bg: "bg-zinc-50 dark:bg-zinc-900/40",
  },
};

export interface Meta {
  label: string;
  tone: Tone;
  description: string;
}

const ACTION_META: Record<Action, Meta> = {
  allow: { label: "Allowed", tone: "green", description: "The answer passed every check and was sent as written." },
  repair: { label: "Repaired", tone: "blue", description: "The answer was fixed (by code or the repair model) and passed the re-check." },
  flag: { label: "Flagged", tone: "amber", description: "Only verified sentences were sent; a human must review the rest." },
  block: { label: "Blocked", tone: "red", description: "Nothing from the models was sent; a safe fallback reply was used." },
  "route:redirect": { label: "Redirected", tone: "grey", description: "The router sent the customer to a secure channel. No model was called." },
  "route:refuse": { label: "Refused", tone: "grey", description: "The router answered with a fixed safe reply. No model was called." },
};

export function actionMeta(action: Action | string): Meta {
  return (ACTION_META as Record<string, Meta>)[action] ?? {
    label: action,
    tone: "grey",
    description: "Unknown action.",
  };
}

export function isRouted(action: Action | string): boolean {
  return action.startsWith("route:");
}

const REVIEW_META: Record<Review, Meta> = {
  none: { label: "No review", tone: "grey", description: "No human review needed." },
  low: { label: "Sample review", tone: "blue", description: "Sampled for a human spot-check." },
  high: { label: "Must review", tone: "red", description: "A human reviewer must check this answer." },
};

export function reviewMeta(review: Review | string): Meta {
  return (REVIEW_META as Record<string, Meta>)[review] ?? { label: review, tone: "grey", description: "" };
}

const VERDICT_META: Record<Verdict, Meta> = {
  supported: { label: "Supported", tone: "green", description: "A source passage entails this sentence." },
  contradicted: { label: "Contradicted", tone: "red", description: "A source passage contradicts this sentence." },
  not_mentioned: { label: "Not mentioned", tone: "amber", description: "No source passage supports this sentence." },
  skipped: { label: "Skipped", tone: "grey", description: "Not checked by NLI (e.g. a standard disclaimer or a number checked exactly)." },
};

export const VERDICTS: Verdict[] = ["supported", "contradicted", "not_mentioned", "skipped"];

export function verdictMeta(verdict: Verdict | string | null | undefined): Meta {
  if (!verdict) return VERDICT_META.skipped;
  return (VERDICT_META as Record<string, Meta>)[verdict] ?? { label: verdict, tone: "grey", description: "" };
}

/** Sentence highlight classes: a tinted background plus a coloured underline (shape cue, not colour only). */
export const VERDICT_HIGHLIGHT: Record<Verdict, string> = {
  supported: "bg-emerald-100/70 decoration-emerald-600 dark:bg-emerald-900/40 dark:decoration-emerald-400",
  contradicted: "bg-rose-100/80 decoration-rose-600 decoration-wavy dark:bg-rose-900/40 dark:decoration-rose-400",
  not_mentioned: "bg-amber-100/80 decoration-amber-600 decoration-dashed dark:bg-amber-900/40 dark:decoration-amber-400",
  skipped: "bg-transparent decoration-zinc-400 decoration-dotted dark:decoration-zinc-500",
};

export function verdictHighlight(verdict: Verdict | string | null | undefined): string {
  return (VERDICT_HIGHLIGHT as Record<string, string>)[verdict ?? "skipped"] ?? VERDICT_HIGHLIGHT.skipped;
}

const NUMERIC_META: Record<NumericVerdict, Meta & { symbol: string }> = {
  verified: { label: "verified", tone: "green", symbol: "✓", description: "Matches the rate card or the exact calculation." },
  contradicted: { label: "contradicted", tone: "red", symbol: "✗", description: "Differs from the rate card or the exact calculation." },
  unsupported: { label: "unsupported", tone: "amber", symbol: "?", description: "No rate card value or calculation backs this number." },
};

export function numericMeta(verdict: NumericVerdict | string) {
  return (NUMERIC_META as Record<string, Meta & { symbol: string }>)[verdict] ?? {
    label: verdict,
    tone: "grey" as Tone,
    symbol: "•",
    description: "",
  };
}

const SEVERITY_META: Record<IssueSeverity, Meta> = {
  block: { label: "block", tone: "red", description: "Must not reach the customer." },
  repair: { label: "repair", tone: "blue", description: "Needs a rewrite by the repair model." },
  code_fix: { label: "code fix", tone: "blue", description: "Fixed deterministically (a standard sentence is appended)." },
  flag: { label: "flag", tone: "amber", description: "Acceptable, but worth a human look." },
};

export function severityMeta(sev: IssueSeverity | string): Meta {
  return (SEVERITY_META as Record<string, Meta>)[sev] ?? { label: sev, tone: "grey", description: "" };
}

/** "groq:openai/gpt-oss-120b" → { provider: "groq", name: "openai/gpt-oss-120b" } */
export function splitModel(model: string | null | undefined): { provider: string; name: string; repaired: boolean } {
  if (!model) return { provider: "", name: "—", repaired: false };
  const repaired = model.startsWith("repair:");
  const rest = repaired ? model.slice("repair:".length) : model;
  const i = rest.indexOf(":");
  return i === -1
    ? { provider: "", name: rest, repaired }
    : { provider: rest.slice(0, i), name: rest.slice(i + 1), repaired };
}

/** Human summary of masked PII, e.g. { PHONE: 1 } → "1 phone number". */
export function describePii(pii: Record<string, number> | null | undefined): string | null {
  if (!pii) return null;
  const names: Record<string, [string, string]> = {
    PHONE: ["phone number", "phone numbers"],
    PAN: ["PAN", "PANs"],
    AADHAAR: ["Aadhaar number", "Aadhaar numbers"],
    EMAIL: ["email address", "email addresses"],
    ACCOUNT: ["account number", "account numbers"],
    CARD: ["card number", "card numbers"],
    IFSC: ["IFSC code", "IFSC codes"],
    UPI: ["UPI ID", "UPI IDs"],
  };
  const parts = Object.entries(pii)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => {
      const [one, many] = names[k] ?? [k.toLowerCase().replace(/_/g, " "), `${k.toLowerCase().replace(/_/g, " ")}s`];
      return `${n} ${n === 1 ? one : many}`;
    });
  if (parts.length === 0) return null;
  if (parts.length === 1) return parts[0];
  return `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}
