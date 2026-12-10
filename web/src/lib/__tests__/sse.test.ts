import { describe, expect, it } from "vitest";
import { readSse, SseParser, type RawSseEvent } from "../sse";

const STREAM =
  'event: stage\ndata: {"stage": "mask", "status": "start"}\n\n' +
  'event: stage\ndata: {"stage": "mask", "status": "done", "ms": 0.1}\n\n' +
  'event: result\ndata: {"log_id": 7, "final_text": "Rates are subject to change."}\n\n';

function parseAll(chunks: string[]): RawSseEvent[] {
  const p = new SseParser();
  const out = chunks.flatMap((c) => p.push(c));
  return [...out, ...p.flush()];
}

describe("SseParser", () => {
  it("parses whole events", () => {
    const evs = parseAll([STREAM]);
    expect(evs.map((e) => e.event)).toEqual(["stage", "stage", "result"]);
    expect(JSON.parse(evs[1].data)).toEqual({ stage: "mask", status: "done", ms: 0.1 });
    expect(JSON.parse(evs[2].data).log_id).toBe(7);
  });

  it("gives the same events for every possible split of the stream", () => {
    const expected = parseAll([STREAM]);
    for (let i = 1; i < STREAM.length; i++) {
      expect(parseAll([STREAM.slice(0, i), STREAM.slice(i)])).toEqual(expected);
    }
  });

  it("handles one character per chunk", () => {
    expect(parseAll(STREAM.split(""))).toEqual(parseAll([STREAM]));
  });

  it("joins multi-line data with newlines", () => {
    const evs = parseAll(['event: result\ndata: {"a":\ndata:  1}\n\n']);
    expect(evs).toHaveLength(1);
    expect(evs[0].data).toBe('{"a":\n 1}');
    expect(JSON.parse(evs[0].data)).toEqual({ a: 1 });
  });

  it("accepts CRLF and lone CR line endings, including a CRLF split across chunks", () => {
    const crlf = STREAM.replace(/\n/g, "\r\n");
    expect(parseAll([crlf])).toEqual(parseAll([STREAM]));
    const at = crlf.indexOf("\r\n") + 1; // split between \r and \n
    expect(parseAll([crlf.slice(0, at), crlf.slice(at)])).toEqual(parseAll([STREAM]));
    expect(parseAll([STREAM.replace(/\n/g, "\r")])).toEqual(parseAll([STREAM]));
  });

  it("ignores comments and keep-alives, strips only one leading space", () => {
    const evs = parseAll([": ping\n\nevent: stage\ndata:   x\n\n"]);
    expect(evs).toEqual([{ event: "stage", data: "  x" }]);
  });

  it("defaults the event name to message and resets it between events", () => {
    const evs = parseAll(["event: error\ndata: a\n\ndata: b\n\n"]);
    expect(evs.map((e) => e.event)).toEqual(["error", "message"]);
  });

  it("dispatches a final event without a trailing blank line on flush", () => {
    const evs = parseAll(['event: result\ndata: {"ok":true}']);
    expect(evs).toEqual([{ event: "result", data: '{"ok":true}' }]);
  });

  it("drops an event with no data lines", () => {
    expect(parseAll(["event: stage\n\n"])).toEqual([]);
  });
});

describe("readSse", () => {
  it("decodes UTF-8 split across byte chunks", async () => {
    const text = 'event: result\ndata: {"final_text": "Rs 5 lakh ₹ — ok"}\n\n';
    const bytes = new TextEncoder().encode(text);
    const cut = bytes.indexOf(0xe2) + 1; // inside the 3-byte "₹"
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(bytes.slice(0, cut));
        c.enqueue(bytes.slice(cut));
        c.close();
      },
    });
    const evs: RawSseEvent[] = [];
    for await (const e of readSse(body)) evs.push(e);
    expect(evs).toHaveLength(1);
    expect(JSON.parse(evs[0].data).final_text).toBe("Rs 5 lakh ₹ — ok");
  });
});
