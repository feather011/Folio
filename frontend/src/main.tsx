import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { Workspace } from "./workspace";
import "@blocknote/math-block/style.css";
import "katex/dist/katex.min.css";
import "./rich-content.css";
import "./styles.css";
import "./workspace-redesign.css";

const client = new QueryClient();
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <Workspace />
  </QueryClientProvider>,
);
