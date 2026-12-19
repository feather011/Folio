import { useCreateBlockNote } from "@blocknote/react";
import { BlockNoteView } from "@blocknote/shadcn";
import "@blocknote/shadcn/style.css";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownToLine, ArrowUpFromLine, FileText, LibraryBig, PanelTop, Save } from "lucide-react";
import { useState } from "react";
import { Chat } from "./chat";
import { richContentExtensions } from "./editor-schema";
import { workspaceNoteSchema } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";
import { WorkspaceEntry } from "./workspace-entry";

type Note = { id: string; title: string; blocks: WorkspaceBlocks; version: number };
type DemoHealth = { status: "ok"; agent_mode: "mock" | "openai"; database: string; app_mode?: never };
type Health = DemoHealth | { status: "ok"; app_mode: "workspace"; database: string };
const noteKey = ["notes", "sample"];

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api/${path}`, options);
  if (response.status === 409) throw new Error("此笔记已有更新。请先复制草稿，再刷新页面。");
  if (!response.ok) throw new Error(`无法完成请求（${response.status}）。`);
  return response.json();
}

export function Workspace() {
  const health = useQuery({ queryKey: ["health"], queryFn: () => api<Health>("health"), retry: false });
  if (health.data?.app_mode === "workspace") return <WorkspaceEntry />;
  if (health.data) return <DemoWorkspace health={health.data} />;
  return (
    <main className="editor-loading">
      {health.isError ? (
        <>
          <p className="error" role="alert">后端未连接。</p>
          <button className="button button-outline" onClick={() => void health.refetch()}>重试</button>
        </>
      ) : <p role="status">正在连接 Folio…</p>}
    </main>
  );
}

function DemoWorkspace({ health }: { health: DemoHealth }) {
  const note = useQuery({ queryKey: noteKey, queryFn: () => api<Note>("notes/sample"), staleTime: Infinity });

  return (
    <div className="workspace">
      <aside className="sidebar" aria-label="知识库导航">
        <div className="brand"><span className="brand-mark"><LibraryBig size={19} /></span>Folio</div>
        <div className="workspace-label"><PanelTop size={15} /><span>个人工作空间</span></div>
        <nav aria-label="笔记">
          <h2>知识库</h2>
          {note.data && <a className="note-link" href="#sample-note" aria-current="page"><FileText size={16} />{note.data.title}</a>}
        </nav>
        <div className="sidebar-status">
          <span className="status-dot" />
          {`本地验证 · ${health.database === "sqlite" ? "SQLite" : "PostgreSQL"}`}
        </div>
      </aside>
      <main className="main" id="sample-note">
        {note.data ? <NoteEditor note={note.data} /> : (
          <div className="editor-loading">
            {note.isError ? <p role="alert">{note.error.message}</p> : <p>正在加载笔记…</p>}
            {note.isError && <button className="button button-outline" onClick={() => void note.refetch()}>重试</button>}
          </div>
        )}
      </main>
      <Chat title={note.data?.title} mode={health.agent_mode} />
    </div>
  );
}

function NoteEditor({ note }: { note: Note }) {
  const cache = useQueryClient();
  const editor = useCreateBlockNote({ schema: workspaceNoteSchema, extensions: richContentExtensions, initialContent: note.blocks });
  const [dirty, setDirty] = useState(false);
  const [markdown, setMarkdown] = useState("");
  const [markdownError, setMarkdownError] = useState("");
  const [markdownStatus, setMarkdownStatus] = useState("");
  const save = useMutation({
    mutationFn: () => api<Note>("notes/sample", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ blocks: editor.document, version: note.version }),
    }),
    onSuccess: (updated) => {
      cache.setQueryData(noteKey, updated);
      setDirty(false);
    },
  });

  function convertMarkdown(action: "import" | "export") {
    setMarkdownError("");
    setMarkdownStatus("");
    try {
      if (action === "export") {
        setMarkdown(editor.blocksToMarkdownLossy());
        setMarkdownStatus("已生成 Markdown。");
      } else {
        const blocks = editor.tryParseMarkdownToBlocks(markdown);
        editor.replaceBlocks(editor.document, blocks);
        setMarkdownStatus("已导入编辑器。");
      }
    } catch {
      setMarkdownError("Markdown 转换失败。");
    }
  }

  return (
    <>
      <div className="editor-toolbar">
        <span><FileText size={15} aria-hidden="true" />知识库 <span aria-hidden="true">/</span> 示例笔记</span>
        <div className="save-controls">
          <span role="status">{save.isPending ? "保存中" : dirty ? "有未保存的修改" : "已保存"}</span>
          <button className="button button-primary" disabled={!dirty || save.isPending} onClick={() => save.mutate()}><Save size={15} />保存</button>
        </div>
      </div>
      <article className="document">
        <h1>{note.title}</h1>
        {save.error && <p className="error" role="alert">{save.error.message}</p>}
        <BlockNoteView editor={editor} theme="light" editable={!save.isPending} onChange={() => setDirty(true)} />
        <details className="markdown">
          <summary>Markdown 导入与导出</summary>
          <label htmlFor="markdown-content">Markdown 内容</label>
          <textarea id="markdown-content" value={markdown} onChange={(event) => setMarkdown(event.target.value)} />
          <div className="markdown-actions">
            <button className="button button-outline" disabled={!markdown.trim() || save.isPending} onClick={() => convertMarkdown("import")}><ArrowUpFromLine size={15} />导入并替换正文</button>
            <button className="button button-outline" onClick={() => convertMarkdown("export")}><ArrowDownToLine size={15} />导出正文</button>
          </div>
          {markdownStatus && <p role="status">{markdownStatus}</p>}
          {markdownError && <p className="error" role="alert">{markdownError}</p>}
        </details>
      </article>
    </>
  );
}
