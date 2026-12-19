import { describe, expect, it } from "vitest";
import { availableTags, canWriteTag, normalizedTagName } from "./tag-state";
import { searchParams, searchState } from "./search-state";

describe("Workspace tags", () => {
  it("normalizes names and blocks an empty or unchanged submission", () => {
    expect(normalizedTagName("  Cafe\u0301\t Review  ")).toBe("Café Review");
    expect(canWriteTag(" ")).toBe(false);
    expect(canWriteTag("笔".repeat(65))).toBe(false);
    expect(canWriteTag(" 策划  方案 ", { id: "tag", name: "策划 方案" })).toBe(false);
    expect(canWriteTag("新方案", { id: "tag", name: "策划 方案" })).toBe(true);
  });

  it("offers unassigned ids and offers a tag again after removal", () => {
    const plan = { id: "plan", name: "计划" };
    const work = { id: "work", name: "工作" };
    expect(availableTags([plan, work], [{ ...plan, name: "旧标题" }])).toEqual([work]);
    expect(availableTags([plan, work], [])).toEqual([plan, work]);
  });

  it("keeps tag-only results, debounces only the term and handles errors", () => {
    expect(searchParams("", "plan").toString()).toBe("tag_id=plan");
    expect(Object.fromEntries(searchParams("年度", "plan"))).toEqual({ q: "年度", tag_id: "plan" });
    expect(searchState("", "", false, undefined, "plan")).toBe("loading");
    expect(searchState("", "", false, 2, "plan")).toBe("results");
    expect(searchState("年度", "年", true, 2, "plan")).toBe("loading");
    expect(searchState("年度", "年度", true, 2, "plan")).toBe("error");
    expect(searchState("", "", false, 0, "plan")).toBe("empty");
    expect(searchState("", "", false, 2)).toBe("idle");
  });
});
