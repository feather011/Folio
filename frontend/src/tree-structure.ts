import type { KnowledgeNode, TrashMode } from "./workspace-api";

export type StructureAction =
  | { type: "move"; node: KnowledgeNode; parentId: string | null }
  | { type: "delete"; node: KnowledgeNode; mode: TrashMode };

type StructureState = { action: StructureAction; error: string | null } | null;

type StructureEvent =
  | { type: "open"; action: StructureAction }
  | { type: "target"; parentId: string | null }
  | { type: "mode"; mode: TrashMode }
  | { type: "failure"; message: string }
  | { type: "cancel" }
  | { type: "success" };

export function reduceStructure(state: StructureState, event: StructureEvent): StructureState {
  switch (event.type) {
    case "open":
      return { action: event.action, error: null };
    case "target":
      return state?.action.type === "move"
        ? { action: { ...state.action, parentId: event.parentId }, error: null }
        : state;
    case "mode":
      return state?.action.type === "delete"
        ? { action: { ...state.action, mode: event.mode }, error: null }
        : state;
    case "failure":
      return state && { ...state, error: event.message };
    case "cancel":
    case "success":
      return null;
  }
}

export function ancestorIds(byId: ReadonlyMap<string, KnowledgeNode>, parentId: string | null) {
  const ancestors = new Set<string>();
  while (parentId !== null && !ancestors.has(parentId)) {
    ancestors.add(parentId);
    parentId = byId.get(parentId)?.parent_id ?? null;
  }
  return ancestors;
}

export function moveTargets(source: KnowledgeNode, byId: ReadonlyMap<string, KnowledgeNode>) {
  const targets: { id: string; label: string }[] = [];
  const counts = new Map<string, number>();
  for (const node of byId.values()) {
    if (source.kind === "folder" && node.kind === "page") continue;
    const ancestors = ancestorIds(byId, node.id);
    if (ancestors.has(source.id)) continue;
    const label = Array.from(ancestors, (id) => byId.get(id)?.title ?? id).reverse().join(" / ");
    targets.push({ id: node.id, label });
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  return targets.map(({ id, label }) => ({
    id,
    label: (counts.get(label) ?? 0) > 1 ? `${label} (${id.slice(0, 8)})` : label,
  })).sort((left, right) => left.label.localeCompare(right.label, "zh-CN"));
}
