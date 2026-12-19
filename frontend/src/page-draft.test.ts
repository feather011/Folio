import { describe, expect, it } from "vitest";
import { hasUnsavedChanges, openDraft, reducePageDraft } from "./page-draft";

describe("page drafts", () => {
  it("advances the base only after save and clears the saved changes", () => {
    const opened = openDraft(1);
    const edited = reducePageDraft(opened, { type: "edit" });
    expect(hasUnsavedChanges(edited)).toBe(true);
    expect(edited.baseVersion).toBe(1);
    const saved = reducePageDraft(edited, { type: "saved", version: 2, changeCount: edited.changeCount });
    expect(saved.baseVersion).toBe(2);
    expect(hasUnsavedChanges(saved)).toBe(false);
  });

  it("keeps edits typed after the submitted snapshot dirty", () => {
    const submitted = reducePageDraft(openDraft(4), { type: "edit" });
    const continued = reducePageDraft(submitted, { type: "edit" });
    const saved = reducePageDraft(continued, { type: "saved", version: 5, changeCount: submitted.changeCount });
    expect(saved.baseVersion).toBe(5);
    expect(hasUnsavedChanges(saved)).toBe(true);
  });

  it("keeps the original baseline and all changes on conflict until an explicit load", () => {
    const edited = reducePageDraft(openDraft(1), { type: "edit" });
    const conflicted = reducePageDraft(edited, { type: "conflict" });
    expect(conflicted).toEqual({ ...edited, conflict: true });
    expect(hasUnsavedChanges(conflicted)).toBe(true);
    const continued = reducePageDraft(conflicted, { type: "edit" });
    expect(continued.conflict).toBe(true);
    expect(continued.baseVersion).toBe(1);
    const loaded = reducePageDraft(continued, { type: "load", version: 3 });
    expect(loaded).toEqual(openDraft(3));
    expect(hasUnsavedChanges(loaded)).toBe(false);
  });

  it("requires an explicit new baseline if a recovered draft predates the current body", () => {
    const restored = reducePageDraft(openDraft(4), { type: "recover", version: 2, latest: 4 });
    expect(restored.baseVersion).toBe(2);
    expect(restored.conflict).toBe(true);
    expect(hasUnsavedChanges(restored)).toBe(true);
    const rebase = reducePageDraft(restored, { type: "rebase", version: 5 });
    expect(rebase).toEqual({ ...restored, baseVersion: 5, conflict: false });
    expect(hasUnsavedChanges(rebase)).toBe(true);
  });
});
