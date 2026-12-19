import type { WorkspaceTag } from "./workspace-api";

export function normalizedTagName(name: string) {
  return name.normalize("NFC").trim().replace(/\s+/gu, " ");
}

export function canWriteTag(name: string, current?: WorkspaceTag) {
  const normalized = normalizedTagName(name);
  return normalized.length > 0 && Array.from(normalized).length <= 64 && normalized !== current?.name;
}

export function availableTags(tags: readonly WorkspaceTag[], assigned: readonly WorkspaceTag[]) {
  const used = new Set(assigned.map(({ id }) => id));
  return tags.filter(({ id }) => !used.has(id));
}
