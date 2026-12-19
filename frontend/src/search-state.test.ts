import { describe, expect, it } from "vitest";
import { searchState } from "./search-state";

describe("workspace search state", () => {
  it("clears the panel for blank input and does not display results for a previous term", () => {
    expect(searchState("", "季度", false, 3)).toBe("idle");
    expect(searchState("目标", "季度", false, 3)).toBe("loading");
    expect(searchState("目标", "季度", true, 0)).toBe("loading");
  });

  it("distinguishes loading, error, empty and populated responses for the current term", () => {
    expect(searchState("目标", "目标", false)).toBe("loading");
    expect(searchState("目标", "目标", true, 3)).toBe("error");
    expect(searchState("目标", "目标", false, 0)).toBe("empty");
    expect(searchState("目标", "目标", false, 2)).toBe("results");
  });
});
