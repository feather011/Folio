type PageDraft = {
  baseVersion: number;
  changeCount: number;
  savedChangeCount: number;
  conflict: boolean;
};

type DraftAction =
  | { type: "edit" }
  | { type: "saved"; version: number; changeCount: number }
  | { type: "conflict" }
  | { type: "recover"; version: number; latest: number }
  | { type: "rebase"; version: number }
  | { type: "load"; version: number };

export function openDraft(version: number): PageDraft {
  return { baseVersion: version, changeCount: 0, savedChangeCount: 0, conflict: false };
}

export function hasUnsavedChanges(draft: PageDraft) {
  return draft.changeCount !== draft.savedChangeCount;
}

export function reducePageDraft(draft: PageDraft, action: DraftAction): PageDraft {
  switch (action.type) {
    case "edit":
      return { ...draft, changeCount: draft.changeCount + 1 };
    case "saved":
      return { ...draft, baseVersion: action.version, savedChangeCount: action.changeCount, conflict: false };
    case "conflict":
      return { ...draft, conflict: true };
    case "recover":
      return { ...openDraft(action.version), changeCount: 1, conflict: action.version !== action.latest };
    case "rebase":
      return { ...draft, baseVersion: action.version, conflict: false };
    case "load":
      return openDraft(action.version);
  }
}
