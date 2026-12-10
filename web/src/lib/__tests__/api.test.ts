import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, errorMessage, httpApi, normalizeRecord } from "../api";
import type { AuditRecord, StageEvent } from "../types";

function sseResponse(chunks: string[], status = 200): Response {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      for (const ch of chunks) c.enqueue(enc.encode(ch));
      c.close();
    },
  });
  return new Response(body, { status, headers: { "Content-Type": "text/event-stream" } });
}

afterEach(() => vi.unstubAllGlobals());

describe("httpApi.askStream", () => {
  it("reports stages and returns the normalized record, across odd chunk splits", async () => {
    const stream =
      'event: stage\ndata: {"stage":"mask","status":"start"}\n\n' +
      'event: stage\ndata: {"stage":"mask","status":"done","ms":0.1}\n\n' +
      'event: result\ndata: {"log_id":9,"action":"route:redirect","review":"none","question_masked":"q","final_text":"t","route":{"action":"redirect"},"chosen_model":null}\n\n';
    const fetchMock = vi.fn().mockResolvedValue(sseResponse([stream.slice(0, 17), stream.slice(17, 90), stream.slice(90)]));
    vi.stubGlobal("fetch", fetchMock);
    const stages: StageEvent[] = [];
    const { record } = await httpApi.askStream({ question: "q" }, { onStage: (e) => stages.push(e) });
    expect(stages.map((s) => `${s.stage}:${s.status}`)).toEqual(["mask:start", "mask:done"]);
    expect(record.log_id).toBe(9);
    expect(record.detail.sources).toEqual([]); // filled in by normalizeRecord
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/ask\/stream$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ question: "q" });
  });

  it("turns a quota error event into a quota ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse(['event: error\ndata: {"message":"429 rate limit reached"}\n\n'])));
    await expect(httpApi.askStream({ question: "q" }, { onStage: () => {} })).rejects.toMatchObject({ kind: "quota" });
  });

  it("shows the backend's 429 detail as-is", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Daily Groq budget used up; try again tomorrow." }), { status: 429 })),
    );
    const err = await httpApi.askStream({ question: "q" }, { onStage: () => {} }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(errorMessage(err)).toBe("Daily Groq budget used up; try again tomorrow.");
  });

  it("maps a network failure to 'backend down' and a stream without result to an error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(httpApi.metrics()).rejects.toMatchObject({ kind: "down" });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse(['event: stage\ndata: {"stage":"mask","status":"start"}\n\n'])));
    await expect(httpApi.askStream({ question: "q" }, { onStage: () => {} })).rejects.toMatchObject({ kind: "stream" });
  });
});

describe("httpApi.log", () => {
  it("sends the action filter to the backend", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] })));
    vi.stubGlobal("fetch", fetchMock);
    await httpApi.log({ limit: 100, needs_review: true, action: "route:redirect" });
    const url = new URL(String(fetchMock.mock.calls[0][0]), "http://x");
    expect(url.pathname).toBe("/api/log");
    expect(Object.fromEntries(url.searchParams)).toEqual({ limit: "100", needs_review: "true", action: "route:redirect" });
  });
});

describe("errorMessage", () => {
  it("falls back to a friendly quota message when there is no detail", () => {
    expect(errorMessage(new ApiError("HTTP 429", 429, "quota"))).toMatch(/quota reached/);
  });
});

describe("normalizeRecord", () => {
  it("fills missing detail fields of a routed record", () => {
    const r = normalizeRecord({ log_id: 1, action: "route:refuse" } as unknown as AuditRecord);
    expect(r.detail).toMatchObject({ candidates: [], audits: [], trace: [], repair: null, decision: null });
    expect(r.reviews).toEqual([]);
    expect(r.pii_found).toEqual({});
  });
});
