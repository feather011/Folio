import { mergeConfig } from "vite";
import base from "./vite.config.ts";
// The isolated rich-content browser test runs on memory-constrained Windows hosts.
// Serving dependencies directly avoids Vite 8/Rolldown's parallel optimize scan.
export default mergeConfig(base, {
  optimizeDeps: {
    noDiscovery: true,
    include: [
      "react",
      "react-dom",
      "react-dom/client",
      "react/jsx-runtime",
      "lucide-react",
      "fast-deep-equal/es6/react.js",
      "debug",
      "dayjs",
      "mermaid",
      "extend",
      "use-sync-external-store/shim/with-selector.js",
      "@assistant-ui/react",
      "@blocknote/react",
      "@blocknote/core",
      "@blocknote/shadcn",
      "@blocknote/math-block",
      "@blocknote/code-block",
    ],
  },
});
