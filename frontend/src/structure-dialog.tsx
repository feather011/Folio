import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import type { KnowledgeNode, TrashMode, TrashPreview } from "./workspace-api";
import { moveTargets } from "./tree-structure";
import type { StructureAction } from "./tree-structure";

export function WorkspaceDialog({ title, pending, cancel, confirm, children }: {
  title: string;
  pending: boolean;
  cancel: () => void;
  confirm: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return (
    <dialog ref={dialog} className="structure-dialog" aria-labelledby="structure-title" aria-describedby="structure-description"
      onCancel={(event) => {
        event.preventDefault();
        if (!pending) cancel();
      }}>
      <form onSubmit={(event) => { event.preventDefault(); confirm(); }}>
        <h2 id="structure-title">{title}</h2>
        {children}
      </form>
    </dialog>
  );
}

export function StructureDialog({ action, byId, pending, error, preview, previewPending, previewError,
  hasChildren, dirty, choose, chooseMode, retryPreview, cancel, confirm }: {
  action: StructureAction;
  byId: ReadonlyMap<string, KnowledgeNode>;
  pending: boolean;
  error: string | null;
  preview?: TrashPreview;
  previewPending: boolean;
  previewError?: string;
  hasChildren: boolean;
  dirty: boolean;
  choose: (id: string | null) => void;
  chooseMode: (mode: TrashMode) => void;
  retryPreview: () => void;
  cancel: () => void;
  confirm: () => void;
}) {
  const moving = action.type === "move";
  const targets = moving ? moveTargets(action.node, byId) : [];
  const missingTarget = moving && action.parentId !== null && !targets.some(({ id }) => id === action.parentId);
  const canConfirm = moving
    ? !missingTarget && action.parentId !== action.node.parent_id
    : !!preview && !previewPending && !previewError;
  return (
    <WorkspaceDialog title={moving ? "移动节点" : "移入回收站"} pending={pending} cancel={cancel} confirm={confirm}>
        <p className="structure-node-title">{action.node.title}</p>
        {moving ? (
          <>
            <label htmlFor="move-parent">目标位置</label>
            <select id="move-parent" value={action.parentId ?? ""} onChange={(event) => choose(event.target.value || null)} disabled={pending}>
              <option value="">Workspace 根目录</option>
              {missingTarget && <option value={action.parentId ?? ""} disabled>原目标位置已不可用</option>}
              {targets.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
            </select>
            <p id="structure-description">可选择同一 Workspace 中的有效父节点。</p>
          </>
        ) : (
          <>
            {hasChildren && (
              <fieldset className="trash-options" disabled={pending}>
                <legend>如何处理子项</legend>
                <label><input type="radio" name="trash-mode" checked={action.mode === "keep-children"}
                  onChange={() => chooseMode("keep-children")} />保留子项并提升一级</label>
                <label><input type="radio" name="trash-mode" checked={action.mode === "subtree"}
                  onChange={() => chooseMode("subtree")} />连同所有子项移入回收站</label>
              </fieldset>
            )}
            <div id="structure-description">
              {previewPending && <p role="status">正在核对影响范围…</p>}
              {preview && !previewPending && !previewError && (
                <>
                  <p>将移入回收站 {preview.node_count} 个节点，其中 {preview.page_count} 个页面。已保存正文及历史可恢复。</p>
                  {preview.promoted_count > 0 && <p>{preview.promoted_count} 个直接子项将移到「{preview.destination_title ?? "Workspace 根目录"}」。</p>}
                </>
              )}
              {dirty && <p>当前正文有未保存的修改，可以先取消并保存。</p>}
            </div>
            {previewError && (
              <div>
                <p className="error" role="alert">{previewError}</p>
                <button type="button" className="button button-outline" onClick={retryPreview}>重新核对</button>
              </div>
            )}
          </>
        )}
        {(error || missingTarget) && <p className="error" role="alert">{error ?? "目标位置已变化，请重新选择。"}</p>}
        <div className="entry-actions">
          <button type="button" className="button button-outline" onClick={cancel} disabled={pending}>取消</button>
          <button type="submit" className="button button-primary" disabled={pending || !canConfirm}>
            {pending ? "处理中…" : moving ? "确认移动" : "确认移入回收站"}
          </button>
        </div>
    </WorkspaceDialog>
  );
}
