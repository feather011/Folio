export type ProposalChangeKind = "added" | "removed" | "changed" | "moved";

export type ProposalDocumentChange = {
  kind: ProposalChangeKind;
  path: string;
  before?: unknown;
  after?: unknown;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasUniqueBlockIds(value: unknown[]): value is Array<Record<string, unknown> & { id: string }> {
  if (!value.every((item) => isRecord(item) && typeof item.id === "string")) return false;
  return new Set(value.map((item) => (item as { id: string }).id)).size === value.length;
}

function collectChanges(before: unknown, after: unknown, path: string, changes: ProposalDocumentChange[]): void {
  if (Object.is(before, after)) return;
  if (Array.isArray(before) && Array.isArray(after)) {
    if (hasUniqueBlockIds(before) && hasUniqueBlockIds(after)) {
      const beforeIndexes = new Map(before.map((item, index) => [item.id, index]));
      const afterIndexes = new Map(after.map((item, index) => [item.id, index]));
      const ids = [...before.map((item) => item.id), ...after.map((item) => item.id).filter((id) => !beforeIndexes.has(id))];
      for (const id of ids) {
        const oldIndex = beforeIndexes.get(id);
        const newIndex = afterIndexes.get(id);
        const childPath = `${path}[id=${JSON.stringify(id)}]`;
        if (oldIndex === undefined) changes.push({ kind: "added", path: childPath, after: after[newIndex!] });
        else if (newIndex === undefined) changes.push({ kind: "removed", path: childPath, before: before[oldIndex] });
        else {
          if (oldIndex !== newIndex) changes.push({ kind: "moved", path: childPath, before: oldIndex, after: newIndex });
          collectChanges(before[oldIndex], after[newIndex], childPath, changes);
        }
      }
      return;
    }
    const length = Math.max(before.length, after.length);
    for (let index = 0; index < length; index += 1) {
      const childPath = `${path}[${index}]`;
      if (index >= before.length) changes.push({ kind: "added", path: childPath, after: after[index] });
      else if (index >= after.length) changes.push({ kind: "removed", path: childPath, before: before[index] });
      else collectChanges(before[index], after[index], childPath, changes);
    }
    return;
  }
  if (isRecord(before) && isRecord(after)) {
    const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort();
    for (const key of keys) {
      const childPath = `${path}.${key}`;
      if (!(key in before)) changes.push({ kind: "added", path: childPath, after: after[key] });
      else if (!(key in after)) changes.push({ kind: "removed", path: childPath, before: before[key] });
      else collectChanges(before[key], after[key], childPath, changes);
    }
    return;
  }
  changes.push({ kind: "changed", path, before, after });
}

export function compareProposalDocuments(before: unknown, after: unknown): ProposalDocumentChange[] {
  const changes: ProposalDocumentChange[] = [];
  collectChanges(before, after, "$", changes);
  return changes;
}

export function formatProposalValue(value: unknown): string {
  if (value === undefined) return "（无）";
  return JSON.stringify(value, null, 2) ?? String(value);
}
