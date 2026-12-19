import { useCreateBlockNote } from "@blocknote/react";
import { BlockNoteView } from "@blocknote/shadcn";
import { X } from "lucide-react";
import { useEffect, useId, useRef } from "react";
import { richContentExtensions } from "./editor-schema";
import { workspaceNoteSchema } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";

type Inline = Extract<WorkspaceBlocks[number], { type: "paragraph" }>["content"][number];

function readableInline(content: Inline[]): Inline[] {
  return content.flatMap((item) => item.type === "link" ? item.content : [item]);
}

function readableBlocks(blocks: WorkspaceBlocks): WorkspaceBlocks {
  return blocks.map((block) => {
    const children = readableBlocks(block.children);
    if (block.type === "image" || block.type === "video" || block.type === "audio" || block.type === "file") {
      const { name, caption } = block.props;
      const label = [name, caption].filter(Boolean).join(" · ");
      return {
        id: block.id, type: "paragraph", children,
        props: { textAlignment: "left", textColor: "default", backgroundColor: "default" },
        content: [{ type: "text", text: label ? `附件 · ${label}` : "附件", styles: {} }],
      };
    }
    if (block.type === "table") {
      const rows = block.content.rows.map(({ cells }) => ({
        cells: cells.every(Array.isArray)
          ? cells.map(readableInline)
          : cells.map((cell) => ({ ...cell, content: readableInline(cell.content) })),
      }));
      return { ...block, children, content: { ...block.content, rows } };
    }
    if (block.type === "codeBlock" || block.type === "mathBlock" || block.type === "folioMermaid" || block.type === "divider") {
      return { ...block, children };
    }
    return { ...block, children, content: readableInline(block.content) };
  });
}

export function MarkdownPagePreview({ title, path, blocks, onClose }: {
  title: string;
  path: string;
  blocks: WorkspaceBlocks;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const editor = useCreateBlockNote({
    schema: workspaceNoteSchema,
    extensions: richContentExtensions,
    initialContent: readableBlocks(blocks),
    domAttributes: { editor: { "aria-readonly": "true" } },
  }, [blocks]);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  function dismiss() {
    dialog.current?.close();
    onClose();
  }

  return (
    <dialog ref={dialog} className="markdown-page-preview" aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        event.stopPropagation();
        dismiss();
      }}>
      <header>
        <h2 id={titleId}>页面预览</h2>
        <button type="button" className="button button-outline" aria-label="关闭预览" onClick={dismiss}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <section className="markdown-page-preview-body" aria-label="正文预览" tabIndex={0}>
        <h3>{title}</h3>
        <p className="markdown-page-preview-path">{path}</p>
        <BlockNoteView editor={editor} theme="light" editable={false} sideMenu={false} formattingToolbar={false}
          linkToolbar={false} slashMenu={false} tableHandles={false} filePanel={false} />
      </section>
    </dialog>
  );
}
