import { createReactInlineContentSpec } from "@blocknote/react";
import { createContext, useContext, useState } from "react";
import { richContentSchema } from "./editor-schema";
import { PAGE_LINK_TYPE, pageLinkDisplay } from "./page-link-state";
import type { PageLinkScope } from "./page-link-state";
import type { PageTarget } from "./workspace-api";

export const PageLinkContext = createContext<{
  scope: PageLinkScope;
  resolved: ReadonlyMap<string, PageTarget>;
  failed: boolean;
} | null>(null);

const pageLink = createReactInlineContentSpec(
  {
    type: PAGE_LINK_TYPE,
    content: "none",
    propSchema: { pageId: { default: "" }, titleSnapshot: { default: "" } },
  },
  {
    render: ({ inlineContent: { props } }) => <PageReference {...props} />,
    toExternalHTML: ({ inlineContent: { props } }) => <span>{props.titleSnapshot}</span>,
  },
);

function PageReference({ pageId, titleSnapshot }: { pageId: string; titleSnapshot: string }) {
  const context = useContext(PageLinkContext);
  const [problem, setProblem] = useState("");
  const { status, label } = pageLinkDisplay(
    titleSnapshot, context?.scope.byId.get(pageId), context?.resolved.get(pageId), context?.failed,
  );
  if (status === "active" && context) {
    return <span contentEditable={false} className="page-reference">
      <a href={`#page-${pageId}`} onClick={(event) => {
        event.preventDefault();
        setProblem("");
        void context.scope.openPage(pageId).catch((error: Error) => setProblem(error.message));
      }}>{label}</a>
      {problem && <span className="error" role="alert"> {problem}</span>}
    </span>;
  }
  const suffix = status === "trash" ? "在回收站" : status === "missing" ? "链接失效" : status === "error" ? "暂不可用" : "";
  return <span contentEditable={false} className="page-reference unavailable" data-link-status={status}>
    {label}{suffix && <small> · {suffix}</small>}
  </span>;
}

export const workspaceNoteSchema = richContentSchema.extend({ inlineContentSpecs: { [PAGE_LINK_TYPE]: pageLink } });
export type WorkspaceBlocks = typeof workspaceNoteSchema.Block[];
