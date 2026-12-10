import { describe, expect, it } from "vitest";
import { systemLabel } from "@/components/metrics/end-to-end";
import metrics from "@/mocks/sample_metrics.json";
import type { EndToEnd } from "../types";

describe("end-to-end results", () => {
  it("names systems for people, not by model id", () => {
    expect(systemLabel("sentinel")).toBe("Sentinel (full pipeline)");
    expect(systemLabel("single:openai/gpt-oss-120b")).toBe("gpt-oss-120b alone");
    expect(systemLabel("single:qwen/qwen3.8-27b")).toBe("qwen3.8-27b alone");
  });

  it("demo data carries the real held-out run, Sentinel first, plus the labelled replay", () => {
    const e2e = metrics.eval.end_to_end as EndToEnd;
    expect(e2e.questions).toBe(152);
    expect(e2e.systems[0].name).toBe("sentinel");
    for (const s of e2e.systems) expect(s.p50_s).toBeTypeOf("number");
    expect(e2e.after_fixes.label).toMatch(/NOT held-out/);
    expect(e2e.after_fixes.sentinel.p50_s).toBeUndefined();
  });
});
