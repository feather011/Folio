import { describe, expect, it } from "vitest";
import { appendTransientSource, clearTransientSources, createTransientSource, defaultContextSearchPolicy } from "./context-transients";

describe("Context run-scoped values", () => {
  it("preserves temporary text exactly while assigning distinct stable source identities", () => {
    const first = createTransientSource("pasted_text", "  原样保留\n文字  ", "source-1");
    const second = createTransientSource("editor_selection", "选区内容", "source-2");
    expect(first?.text).toBe("  原样保留\n文字  ");
    expect(appendTransientSource([first!], second).map(({ id }) => id)).toEqual(["source-1", "source-2"]);
    expect(createTransientSource("editor_current", "   ", "blank")).toBeNull();
    expect(clearTransientSources()).toEqual([]);
  });

  it("keeps keyword and semantic defaults independent by mode", () => {
    expect(defaultContextSearchPolicy("research")).toMatchObject({ keyword_enabled: true, semantic_enabled: true });
    expect(defaultContextSearchPolicy("editing")).toMatchObject({ keyword_enabled: true, semantic_enabled: false });
    expect(defaultContextSearchPolicy("curator")).toMatchObject({ keyword_enabled: true, semantic_enabled: true });
  });
});
