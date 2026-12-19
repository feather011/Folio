import { knowledgeAncestors, knowledgePath } from "./knowledge-navigation";
import type { KnowledgeNode } from "./workspace-api";

export function PageBreadcrumbs({ byId, page, root, navigate }: {
  byId: ReadonlyMap<string, KnowledgeNode>;
  page: KnowledgeNode;
  root: string;
  navigate: (id: string | null) => void;
}) {
  return (
    <nav className="page-breadcrumbs" aria-label="页面路径">
      <ol>
        <li><button type="button" onClick={() => navigate(null)}>{root}</button></li>
        {knowledgeAncestors(byId, page).map((node) =>
          <li key={node.id}><button type="button" onClick={() => navigate(node.id)}>{node.title}</button></li>)}
        <li aria-current="page">{page.title}</li>
      </ol>
    </nav>
  );
}

export function RecentPages({ byId, pages, root, navigate }: {
  byId: ReadonlyMap<string, KnowledgeNode>;
  pages: KnowledgeNode[];
  root: string;
  navigate: (id: string) => void;
}) {
  return (
    <nav className="recent-pages" aria-label="最近打开">
      <h2>最近打开</h2>
      {pages.length === 0 ? <p>暂无最近打开的页面。</p> : <ul>
        {pages.map((node) => <li key={node.id}>
          <button type="button" className="tree-node" onClick={() => navigate(node.id)}>
            <span className="tree-node-title">{node.title}</span>
            <small>{knowledgePath(byId, node, root)}</small>
          </button>
        </li>)}
      </ul>}
    </nav>
  );
}
