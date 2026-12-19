import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";
import { Tags } from "lucide-react";
import { useState } from "react";
import { availableTags, canWriteTag, normalizedTagName } from "./tag-state";
import { workspaceRequest, workspaceSearchKey, workspaceTagsKey } from "./workspace-api";
import type { WorkspaceTag } from "./workspace-api";

type Scope = { workspaceId: string; token: string };
type TagList = UseQueryResult<WorkspaceTag[]>;

export function useWorkspaceTags({ workspaceId, token }: Scope) {
  return useQuery({
    queryKey: workspaceTagsKey(workspaceId),
    queryFn: ({ signal }) => workspaceRequest<WorkspaceTag[]>(token, `/${workspaceId}/tags`, { signal }),
    retry: false,
  });
}

export function WorkspaceTagManager({ workspaceId, token, tags }: Scope & { tags: TagList }) {
  const cache = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<WorkspaceTag>();
  const path = `/${workspaceId}/tags`;
  const change = useMutation({
    mutationFn: async (operation: { type: "delete"; tag: WorkspaceTag } | { type: "write"; name: string; tag?: WorkspaceTag }) => {
      if (operation.type === "delete") {
        await workspaceRequest(token, `${path}/${operation.tag.id}`, { method: "DELETE" });
      } else {
        await workspaceRequest<WorkspaceTag>(token, operation.tag ? `${path}/${operation.tag.id}` : path, {
          method: operation.tag ? "PATCH" : "POST", body: JSON.stringify({ name: operation.name }),
        });
      }
    },
    onSuccess: async (_result, operation) => {
      const key = workspaceTagsKey(workspaceId);
      if (operation.type === "delete") {
        cache.setQueriesData<WorkspaceTag[]>({ queryKey: key }, (current) =>
          current?.filter(({ id }) => id !== operation.tag.id));
      }
      await Promise.all([
        cache.invalidateQueries({ queryKey: key }),
        cache.invalidateQueries({ queryKey: workspaceSearchKey(workspaceId) }),
      ]);
      if (operation.type === "write" || editing?.id === operation.tag?.id) {
        setName("");
        setEditing(undefined);
      }
    },
  });

  function edit(tag?: WorkspaceTag) {
    change.reset();
    setEditing(tag);
    setName(tag?.name ?? "");
  }

  return (
    <section className="workspace-tags" aria-label="工作空间标签">
      <button type="button" className="button button-outline" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Tags size={15} aria-hidden="true" />标签管理
      </button>
      {open && <div className="tag-manager">
        {tags.isPending && <p role="status">正在加载标签…</p>}
        {tags.isError && <div><p role="alert" className="error">{tags.error.message}</p>
          <button type="button" className="button button-outline" onClick={() => void tags.refetch()}>重试标签</button></div>}
        {tags.data?.length === 0 && <p>暂无标签。</p>}
        {tags.data && <form className="tag-name-form" onSubmit={(event) => {
          event.preventDefault();
          if (!change.isPending && canWriteTag(name, editing)) {
            change.mutate({ type: "write", name: normalizedTagName(name), tag: editing });
          }
        }}>
          <label htmlFor="workspace-tag-name">{editing ? "新的标签名称" : "标签名称"}</label>
          <input id="workspace-tag-name" value={name} onChange={(event) => setName(event.target.value)} disabled={change.isPending} />
          <div className="tag-actions">
            <button type="submit" className="button button-primary" disabled={change.isPending || !canWriteTag(name, editing)}>
              {editing ? "保存标签名称" : "创建标签"}
            </button>
            {editing && <button type="button" className="button button-outline" disabled={change.isPending}
              onClick={() => edit()}>取消重命名</button>}
          </div>
        </form>}
        {change.isError && <p role="alert" className="error">{change.error.message}</p>}
        {!!tags.data?.length && <ul className="tag-list" aria-label="标签列表">
          {tags.data.map((tag) => <li key={tag.id}>
            <span>{tag.name}</span>
            <div className="tag-actions">
              <button type="button" className="button button-outline" disabled={change.isPending}
                aria-label={`重命名标签 ${tag.name}`} onClick={() => edit(tag)}>重命名</button>
              <button type="button" className="button button-outline" disabled={change.isPending}
                aria-label={`删除标签 ${tag.name}`} onClick={() => {
                  if (window.confirm(`删除标签「${tag.name}」及所有页面关联？`)) change.mutate({ type: "delete", tag });
                }}>删除</button>
            </div>
          </li>)}
        </ul>}
      </div>}
    </section>
  );
}

export function PageTags({ workspaceId, token, pageId, tags }: Scope & { pageId: string; tags: TagList }) {
  const cache = useQueryClient();
  const [picked, setPicked] = useState("");
  const key = [...workspaceTagsKey(workspaceId), pageId];
  const path = `/${workspaceId}/pages/${pageId}/tags`;
  const assigned = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => workspaceRequest<WorkspaceTag[]>(token, path, { signal }),
    retry: false,
  });
  const change = useMutation({
    mutationFn: ({ tagId, add }: { tagId: string; add: boolean }) =>
      workspaceRequest<void>(token, `${path}/${tagId}`, { method: add ? "PUT" : "DELETE" }),
    onSuccess: async () => {
      setPicked("");
      await Promise.all([
        cache.invalidateQueries({ queryKey: key, exact: true }),
        cache.invalidateQueries({ queryKey: workspaceSearchKey(workspaceId) }),
      ]);
    },
  });
  const options = availableTags(tags.data ?? [], assigned.data ?? []);
  const tagToAdd = options.some(({ id }) => id === picked) ? picked : "";
  const problem = assigned.error ?? tags.error ?? change.error;

  return (
    <section className="page-tags" aria-label="页面标签">
      <h2>页面标签</h2>
      {(assigned.isPending || tags.isPending) && <p role="status">正在加载页面标签…</p>}
      {problem && <div><p role="alert" className="error">{problem.message}</p>
        {(assigned.isError || tags.isError) && <button type="button" className="button button-outline"
          onClick={() => { if (assigned.isError) void assigned.refetch(); if (tags.isError) void tags.refetch(); }}>重试标签</button>}</div>}
      {assigned.data?.length === 0 && <p>此页面暂无标签。</p>}
      {!!assigned.data?.length && <ul className="tag-chips" aria-label="已关联标签">
        {assigned.data.map(({ id, name }) => <li key={id}>
          <span>{name}</span>
          <button type="button" disabled={change.isPending} aria-label={`移除标签 ${name}`}
            onClick={() => change.mutate({ tagId: id, add: false })}>×</button>
        </li>)}
      </ul>}
      {assigned.data && options.length > 0 && <div className="tag-actions">
        <select className="tag-select" aria-label="选择要添加的标签" value={tagToAdd} disabled={change.isPending}
          onChange={(event) => setPicked(event.target.value)}>
          <option value="">选择标签</option>
          {options.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select>
        <button type="button" className="button button-outline" disabled={!tagToAdd || change.isPending}
          onClick={() => change.mutate({ tagId: tagToAdd, add: true })}>添加标签</button>
      </div>}
    </section>
  );
}
