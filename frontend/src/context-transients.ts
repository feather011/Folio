export type TransientSource = {
  id: string;
  kind: "editor_current" | "editor_selection" | "pasted_text";
  text: string;
};

export function createTransientSource(
  kind: TransientSource["kind"],
  text: string,
  id: string = crypto.randomUUID(),
): TransientSource | null {
  return text.trim() ? { id, kind, text } : null;
}

export function appendTransientSource(
  current: readonly TransientSource[],
  source: TransientSource | null,
): TransientSource[] {
  return source ? [...current, source] : [...current];
}

export function clearTransientSources(): TransientSource[] {
  return [];
}

export function defaultContextSearchPolicy(mode_id: "research" | "editing" | "curator") {
  return {
    mode_id,
    scope_mode: "workspace" as const,
    keyword_enabled: true,
    semantic_enabled: mode_id !== "editing",
    selectors: [],
  };
}
