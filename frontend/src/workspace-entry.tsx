import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LibraryBig } from "lucide-react";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { KnowledgeWorkspace } from "./knowledge-workspace";
import type { DraftMemory } from "./local-page-drafts";
import { InvalidLocalToken, workspaceRequest } from "./workspace-api";
import type { WorkspaceSummary } from "./workspace-api";

const sessionKey = "folio.workspace.local-token";
const workspaceKey = ["workspaces", "default"];

function enterWorkspace(token: string, signal?: AbortSignal) {
  return workspaceRequest<WorkspaceSummary>(token, "/default", { method: "POST", signal });
}

export function WorkspaceEntry() {
  const cache = useQueryClient();
  const [sessionToken, setSessionToken] = useState(() => sessionStorage.getItem(sessionKey));
  const [input, setInput] = useState("");
  const [accessError, setAccessError] = useState("");
  const [draftMemory] = useState<DraftMemory>(() => new Map());
  const workspace = useQuery({
    queryKey: workspaceKey,
    queryFn: ({ signal }) => enterWorkspace(sessionToken ?? "", signal),
    enabled: sessionToken !== null,
    retry: false,
    staleTime: Infinity,
  });
  const login = useMutation({
    mutationFn: (token: string) => enterWorkspace(token),
    gcTime: 0,
    onSuccess: (data, token) => {
      sessionStorage.setItem(sessionKey, token);
      cache.setQueryData(workspaceKey, data);
      setSessionToken(token);
      setInput("");
      setAccessError("");
    },
  });
  const expired = workspace.error instanceof InvalidLocalToken;

  useEffect(() => {
    if (expired) sessionStorage.removeItem(sessionKey);
  }, [expired]);

  useEffect(() => {
    function warnBeforeLeaving(event: BeforeUnloadEvent) {
      if ([...draftMemory.values()].some(({ record }) => record !== null)) event.preventDefault();
    }
    window.addEventListener("beforeunload", warnBeforeLeaving);
    return () => window.removeEventListener("beforeunload", warnBeforeLeaving);
  }, [draftMemory]);

  function signOut() {
    sessionStorage.removeItem(sessionKey);
    setSessionToken(null);
    setInput("");
    login.reset();
    cache.removeQueries({ queryKey: ["workspaces"] });
  }

  function accessLost() {
    if (sessionStorage.getItem(sessionKey) !== sessionToken) return;
    signOut();
    setAccessError("工作空间访问已失效，请重新验证。");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (input.trim() && !login.isPending) login.mutate(input.trim());
  }

  if (sessionToken !== null && workspace.data && !expired) {
    return <KnowledgeWorkspace key={`${workspace.data.owner_id}/${workspace.data.id}`}
      workspace={workspace.data} token={sessionToken} signOut={signOut} accessLost={accessLost} draftMemory={draftMemory} />;
  }

  if (sessionToken !== null && !expired) {
    return (
      <main className="workspace-entry">
        <div className="workspace-entry-card">
          {workspace.isError ? (
            <>
              <p className="error" role="alert">{workspace.error.message}</p>
              <div className="entry-actions">
                <button className="button button-primary" onClick={() => void workspace.refetch()}>重试</button>
                <button className="button button-outline" onClick={signOut}>退出工作空间</button>
              </div>
            </>
          ) : <p role="status">正在打开工作空间…</p>}
        </div>
      </main>
    );
  }

  const error = login.error ?? (expired ? workspace.error : null);
  return (
    <main className="workspace-entry">
      <section className="workspace-entry-card" aria-labelledby="workspace-entry-title">
        <div className="brand"><span className="brand-mark"><LibraryBig size={19} aria-hidden="true" /></span>Folio</div>
        <h1 id="workspace-entry-title">进入工作空间</h1>
        <form onSubmit={submit}>
          <label htmlFor="local-workspace-token">本机开发令牌</label>
          <input
            id="local-workspace-token"
            type="password"
            autoComplete="off"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            required
          />
          {(error || accessError) && <p className="error" role="alert">{error?.message ?? accessError}</p>}
          <button className="button button-primary" disabled={!input.trim() || login.isPending}>
            {login.isPending ? "正在验证…" : "进入 Workspace"}
          </button>
        </form>
      </section>
    </main>
  );
}
