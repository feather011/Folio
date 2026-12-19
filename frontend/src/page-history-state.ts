import type { PageRevisionSummary } from "./workspace-api";

export function selectedRevision(revisions: PageRevisionSummary[], requested?: number) {
  return revisions.find(({ version }) => version === requested) ?? revisions[0];
}

export function historyRequestState<T>(query: { isPending: boolean; isError: boolean; data?: T }) {
  if (query.isPending) return "loading";
  if (query.isError) return "error";
  return query.data ? "ready" : "empty";
}

export function revisionRestorePrompt(revision: number, dirty: boolean) {
  const question = `将历史版本 ${revision} 恢复为新版本？`;
  return dirty ? question + "恢复成功后会丢弃编辑器中未保存的内容。" : question;
}

export function restoreFeedback(message: string | undefined, conflict: boolean) {
  return conflict ? [message, "请核对当前版本，再确认是否恢复。"].filter(Boolean).join(" ") : message;
}
