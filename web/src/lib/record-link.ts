// Helpers for deep links to one audit record: /log/<id>.

/** Parse the [id] route segment. Only positive integers without leading zeros are valid log ids. */
export function parseLogId(raw: string | string[] | undefined | null): number | null {
  if (typeof raw !== "string") return null;
  const s = decodeURIComponent(raw).trim();
  if (!/^[1-9]\d{0,15}$/.test(s)) return null;
  const n = Number(s);
  return Number.isSafeInteger(n) ? n : null;
}

export function recordPath(id: number): string {
  return `/log/${id}`;
}

/** Absolute URL for sharing; origin is passed in so this stays testable and SSR-safe. */
export function recordUrl(id: number, origin: string): string {
  return `${origin.replace(/\/+$/, "")}${recordPath(id)}`;
}
