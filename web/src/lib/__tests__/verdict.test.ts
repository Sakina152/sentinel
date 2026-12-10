import { describe, expect, it } from "vitest";
import type { Action, Verdict } from "../types";
import {
  actionMeta,
  describePii,
  isRouted,
  numericMeta,
  reviewMeta,
  splitModel,
  TONE_CLASSES,
  verdictHighlight,
  verdictMeta,
  VERDICTS,
} from "../verdict";

describe("verdict → label/colour mapping", () => {
  it("maps each sentence verdict to its label and tone", () => {
    const expected: Record<Verdict, [string, string]> = {
      supported: ["Supported", "green"],
      contradicted: ["Contradicted", "red"],
      not_mentioned: ["Not mentioned", "amber"],
      skipped: ["Skipped", "grey"],
    };
    for (const v of VERDICTS) {
      expect([verdictMeta(v).label, verdictMeta(v).tone]).toEqual(expected[v]);
    }
  });

  it("uses a different highlight per verdict, and a non-colour cue for the problem verdicts", () => {
    const classes = VERDICTS.map(verdictHighlight);
    expect(new Set(classes).size).toBe(VERDICTS.length);
    expect(verdictHighlight("contradicted")).toContain("decoration-wavy");
    expect(verdictHighlight("not_mentioned")).toContain("decoration-dashed");
  });

  it("treats a missing or unknown verdict as skipped/grey instead of crashing", () => {
    expect(verdictMeta(null).label).toBe("Skipped");
    expect(verdictMeta(undefined).tone).toBe("grey");
    expect(verdictMeta("something_new").tone).toBe("grey");
    expect(verdictHighlight(null)).toBe(verdictHighlight("skipped"));
  });

  it("colours decisions: allow green, repair blue, flag amber, block red, route grey", () => {
    const expected: Record<Action, string> = {
      allow: "green",
      repair: "blue",
      flag: "amber",
      block: "red",
      "route:redirect": "grey",
      "route:refuse": "grey",
    };
    for (const [a, tone] of Object.entries(expected)) expect(actionMeta(a).tone).toBe(tone);
    expect(isRouted("route:refuse")).toBe(true);
    expect(isRouted("flag")).toBe(false);
    expect(actionMeta("route:something").tone).toBe("grey");
  });

  it("has classes for every tone", () => {
    for (const t of Object.values(TONE_CLASSES)) expect(t.badge.length).toBeGreaterThan(0);
  });

  it("maps numeric verdicts to a symbol", () => {
    expect(numericMeta("verified")).toMatchObject({ symbol: "✓", tone: "green" });
    expect(numericMeta("contradicted")).toMatchObject({ symbol: "✗", tone: "red" });
    expect(numericMeta("unsupported").tone).toBe("amber");
  });

  it("labels review levels", () => {
    expect(reviewMeta("high").label).toBe("Must review");
    expect(reviewMeta("none").tone).toBe("grey");
  });
});

describe("helpers", () => {
  it("splits provider-prefixed model ids, including repair: ones", () => {
    expect(splitModel("groq:openai/gpt-oss-120b")).toEqual({ provider: "groq", name: "openai/gpt-oss-120b", repaired: false });
    expect(splitModel("repair:groq:openai/gpt-oss-20b")).toEqual({ provider: "groq", name: "openai/gpt-oss-20b", repaired: true });
    expect(splitModel(null).name).toBe("—");
  });

  it("describes masked PII in words", () => {
    expect(describePii({ PHONE: 1 })).toBe("1 phone number");
    expect(describePii({ PHONE: 2, PAN: 1 })).toBe("2 phone numbers and 1 PAN");
    expect(describePii({})).toBeNull();
    expect(describePii({ PHONE: 0 })).toBeNull();
  });
});
