import { beforeEach, describe, expect, it } from "vitest";
import { parseLogId, recordPath, recordUrl } from "../record-link";
import { getApi } from "../api";
import { mockLog, resetMockState } from "../mock";

describe("parseLogId", () => {
  it("accepts positive integers", () => {
    expect(parseLogId("1")).toBe(1);
    expect(parseLogId("42")).toBe(42);
    expect(parseLogId(" 7 ")).toBe(7);
  });

  it("rejects anything that is not a plain positive integer", () => {
    for (const bad of ["0", "-1", "01", "1.5", "1e3", "abc", "", "4abc", "%20", "99999999999999999"]) {
      expect(parseLogId(bad), bad).toBeNull();
    }
    expect(parseLogId(undefined)).toBeNull();
    expect(parseLogId(null)).toBeNull();
    expect(parseLogId(["1"])).toBeNull();
  });

  it("decodes URL-encoded segments", () => {
    expect(parseLogId("%31%32")).toBe(12);
  });
});

describe("record links", () => {
  it("builds the path and an absolute URL", () => {
    expect(recordPath(5)).toBe("/log/5");
    expect(recordUrl(5, "https://sentinel.example.app/")).toBe("https://sentinel.example.app/log/5");
    expect(recordUrl(5, "http://localhost:3000")).toBe("http://localhost:3000/log/5");
  });
});

describe("demo API for the record route", () => {
  beforeEach(() => resetMockState());

  it("loads a demo record by id and returns a not_found error for unknown ids", async () => {
    const api = getApi(true);
    const r = await api.record(3);
    expect(r.log_id).toBe(3);
    expect(r.reviews).toEqual([]);
    await expect(api.record(999)).rejects.toMatchObject({ kind: "not_found", status: 404 });
  });

  it("filters the log by action like the backend's ?action=", async () => {
    expect(mockLog(50, false, "block").items.map((r) => r.action)).toEqual(["block"]);
    const items = (await getApi(true).log({ action: "route:redirect" })).items;
    expect(items).toHaveLength(1);
    expect(items[0].action).toBe("route:redirect");
  });
});
