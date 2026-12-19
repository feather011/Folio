import { useCreateBlockNote } from "@blocknote/react";
import { BlockNoteView } from "@blocknote/shadcn";
import { richContentExtensions } from "./editor-schema";
import { inspectRichContentCompatibility } from "./rich-content-contract";
import { workspaceNoteSchema } from "./page-link-schema";
import type { WorkspaceBlocks } from "./page-link-schema";

export function RichDocumentPreview({ label, blocks }: { label: string; blocks: WorkspaceBlocks }) {
  const compatibility = inspectRichContentCompatibility(blocks);
  if (compatibility.unknownBlockTypes.length || compatibility.unknownInlineTypes.length) {
    return <section className="rich-content-compatibility-warning" role="alert">
      <p>{label}包含当前版本尚未支持的内容，已显示原始数据以避免静默丢失。</p>
      <pre>{JSON.stringify(blocks, null, 2)}</pre>
    </section>;
  }
  const editor = useCreateBlockNote({
    schema: workspaceNoteSchema,
    extensions: richContentExtensions,
    initialContent: blocks,
    domAttributes: { editor: { "aria-label": label, "aria-readonly": "true" } },
  }, [blocks, label]);
  return <div className="folio-document-preview" data-testid="rich-document-preview">
    <BlockNoteView editor={editor} theme="light" editable={false} />
  </div>;
}
