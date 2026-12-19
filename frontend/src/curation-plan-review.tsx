import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CircleAlert, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { workspaceRequest } from "./workspace-api";

type CurationAction = {
  id: string; action_type: "set_tag" | "move_node" | "rename_node" | "proposal_review";
  target_id: string | null; operation: Record<string, unknown> | null; status: string;
  result_code: string | null; current_target_title: string | null; destination_title: string | null;
};
type CurationPlan = { id: string; summary: string; status: string; expires_at: string; actions: CurationAction[] };

const planStatuses = new Set(["pending", "partial", "completed", "rejected", "expired"]);
const actionStatuses = new Set(["pending", "applied", "stale", "unavailable", "rejected", "expired"]);
const actionTypes = new Set(["set_tag", "move_node", "rename_node", "proposal_review"]);

// 工具结果仅表示运行内候选，真正的审核入口必须来自提交后的方案 API。
export function renderCurationPlanActivity(value: unknown) {
  const result = value && typeof value === "object" ? value as Record<string, unknown> : null;
  const plan = result?.curation_plan;
  const id = plan && typeof plan === "object" ? (plan as Record<string, unknown>).plan_id : null;
  return typeof id === "string"
    ? <p>整理方案候选已准备；运行成功后，可在会话产物中查看审核状态。</p>
    : <p>整理方案状态暂不可用，请查看运行结果。</p>;
}

export function parseCurationPlans(value: unknown): CurationPlan[] | null {
  if (!Array.isArray(value)) return null;
  const plans: CurationPlan[] = [];
  for (const raw of value) {
    if (!raw || typeof raw !== "object") return null;
    const plan = raw as Record<string, unknown>;
    if (typeof plan.id !== "string" || typeof plan.summary !== "string"
        || typeof plan.status !== "string" || !planStatuses.has(plan.status)
        || typeof plan.expires_at !== "string" || !Array.isArray(plan.actions)) return null;
    const actions: CurationAction[] = [];
    for (const item of plan.actions) {
      if (!item || typeof item !== "object") return null;
      const action = item as Record<string, unknown>;
      if (typeof action.id !== "string" || typeof action.action_type !== "string"
          || !actionTypes.has(action.action_type) || typeof action.status !== "string"
          || !actionStatuses.has(action.status)
          || !(typeof action.target_id === "string" || action.target_id === null)
          || !(typeof action.operation === "object" && action.operation !== null || action.operation === null)
          || !(typeof action.result_code === "string" || action.result_code === null)
          || !(typeof action.current_target_title === "string" || action.current_target_title === null)
          || !(typeof action.destination_title === "string" || action.destination_title === null)) return null;
      actions.push(action as unknown as CurationAction);
    }
    plans.push({ ...plan, actions } as CurationPlan);
  }
  return plans;
}

export function CurationPlanArtifactLaunchers({ token, workspaceId, sessionId, onOpen }: {
  token: string; workspaceId: string; sessionId: string; onOpen: (planId: string) => void;
}) {
  const key = ["workspaces", workspaceId, "sessions", sessionId, "curation-plans"] as const;
  const query = useQuery({ queryKey: key, queryFn: async ({ signal }) => {
    const value = await workspaceRequest<unknown>(token, `/${workspaceId}/sessions/${sessionId}/curation-plans`, { signal });
    const parsed = parseCurationPlans(value);
    if (parsed === null) throw new Error("整理方案响应格式无效。");
    return parsed;
  }, retry: false });
  const available = (query.data ?? []).filter((plan) => plan.actions.length > 0);
  if (!available.length) return null;
  return <section className="agent-artifact-launchers" aria-label="整理方案">
    {available.map((plan) => <button type="button" key={plan.id} data-artifact-plan-id={plan.id} onClick={() => onOpen(plan.id)}>
      <span>{plan.summary}</span><small>{plan.actions.filter((action) => action.status === "pending").length} 项待审核</small>
    </button>)}
  </section>;
}

export function curationActionLabel(action: CurationAction) {
  const operation = action.operation ?? {};
  if (action.action_type === "set_tag") {
    return `${operation.present ? "添加" : "移除"}标签「${String(operation.tag_name ?? "")}」`;
  }
  if (action.action_type === "move_node") return `移动到${action.destination_title ?? "工作区根目录"}`;
  if (action.action_type === "rename_node") return `重命名为「${String(operation.title ?? "")}」`;
  return "通过页面提案审核内容变更";
}

const stateLabels: Record<string, string> = {
  pending: "待确认", applied: "已执行", stale: "资料已变化，需重新分析", unavailable: "目标或来源不可用",
  rejected: "已拒绝", expired: "已过期",
};

export function CurationPlanReview({ token, workspaceId, sessionId, onApplied, onOpenTarget, initialPlanId = null }: {
  token: string; workspaceId: string; sessionId: string; onApplied: () => Promise<unknown>;
  onOpenTarget?: (pageId: string) => void;
  initialPlanId?: string | null;
}) {
  const cache = useQueryClient();
  const key = ["workspaces", workspaceId, "sessions", sessionId, "curation-plans"] as const;
  const base = `/${workspaceId}/sessions/${sessionId}/curation-plans`;
  const [selected, setSelected] = useState<string[]>([]);
  const plans = useQuery({ queryKey: key, queryFn: async ({ signal }) => {
    const value = await workspaceRequest<unknown>(token, base, { signal });
    const parsed = parseCurationPlans(value);
    if (parsed === null) throw new Error("整理方案响应格式无效。");
    return parsed;
  }, retry: false });
  useEffect(() => setSelected([]), [sessionId]);
  const update = (item: CurationPlan) => {
    cache.setQueryData<CurationPlan[]>(key, (old) => old?.map((plan) => plan.id === item.id ? item : plan));
  };
  const confirm = useMutation({ mutationFn: async ({ planId, actionIds }: { planId: string; actionIds: string[] }) => {
    let result: CurationPlan | undefined;
    for (const actionId of actionIds) {
      result = await workspaceRequest<CurationPlan>(token, `${base}/${planId}/actions/${actionId}/confirm`, { method: "POST" });
      update(result);
    }
    return result;
  }, onSuccess: async () => { setSelected([]); await Promise.all([cache.invalidateQueries({ queryKey: key }), onApplied()]); } });
  const reject = useMutation({ mutationFn: async ({ planId, actionId }: { planId: string; actionId: string }) =>
    workspaceRequest<CurationPlan>(token, `${base}/${planId}/actions/${actionId}/reject`, { method: "POST" }),
  onSuccess: async (item) => { update(item); await cache.invalidateQueries({ queryKey: key }); } });
  const visible = useMemo(() => (plans.data ?? []).filter((plan) => plan.actions.length
    && (!initialPlanId || plan.id === initialPlanId)), [plans.data, initialPlanId]);
  if (plans.isPending) return <section className="curation-plan-review" aria-label="整理方案"><p role="status">正在读取整理方案…</p></section>;
  if (plans.isError) return <section className="curation-plan-review" aria-label="整理方案"><p role="alert">整理方案加载失败。</p>
    <button type="button" onClick={() => void plans.refetch()}>重试</button></section>;
  if (!visible.length) return null;
  return <section className="curation-plan-review" aria-label="整理方案">
    <details className="curation-plan-disclosure" open={Boolean(initialPlanId)}>
    <summary><strong>整理方案</strong><span>{visible.reduce((count, plan) => count + plan.actions.filter((action) => action.status === "pending").length, 0)} 项待审核</span><small>仅在你确认后更改知识库</small></summary>
    {visible.map((plan) => {
      const pending = plan.actions.filter((action) => action.status === "pending" && action.target_id && action.operation);
      const chosen = pending.filter((action) => selected.includes(action.id));
      const applied = plan.actions.filter((action) => action.status === "applied");
      const appliedTargets = new Set(applied.flatMap((action) => action.target_id ? [action.target_id] : []));
      return <article className="curation-plan-card" key={plan.id}>
        <div className="curation-plan-heading"><strong>{plan.summary}</strong><span>{plan.status === "pending" ? "待审核" : plan.status === "partial" ? "部分完成" : plan.status === "completed" ? "已完成" : plan.status === "expired" ? "已过期" : "已结束"}</span></div>
        <small>已确认执行 {applied.length}/{plan.actions.length} 项，涉及 {appliedTargets.size} 个可访问目标{applied.some((action) => !action.target_id) ? "；部分目标不可用" : ""}</small>
        <ul>{plan.actions.map((action) => <li key={action.id} className={`curation-action is-${action.status}`}>
          {action.status === "pending" && action.target_id && action.operation && <input type="checkbox"
            aria-label={`选择 ${curationActionLabel(action)}：${action.current_target_title ?? "目标页面"}`}
            checked={selected.includes(action.id)} onChange={(event) => setSelected((items) => event.target.checked
              ? [...items, action.id] : items.filter((id) => id !== action.id))} />}
          {action.status === "pending" && action.target_id && action.operation
            ? <span><button type="button" className="curation-target-trigger"
                aria-label={`查看目标 ${action.current_target_title ?? "目标页面"}`}
                onClick={() => onOpenTarget?.(action.target_id!)}>{action.current_target_title ?? "目标页面"}</button>
                <span> · {curationActionLabel(action)}</span></span>
            : <span>{action.current_target_title ?? "受影响资料"} · {stateLabels[action.status] ?? action.status}</span>}
          {action.status === "pending" && action.target_id && action.operation && <span className="curation-row-actions">
            <button type="button" aria-label={`确认 ${action.current_target_title ?? "操作"}`}
              disabled={confirm.isPending || reject.isPending}
              onClick={() => confirm.mutate({ planId: plan.id, actionIds: [action.id] })}><Check size={14} /></button>
            <button type="button" aria-label={`拒绝 ${action.current_target_title ?? "操作"}`}
              disabled={confirm.isPending || reject.isPending}
              onClick={() => reject.mutate({ planId: plan.id, actionId: action.id })}><X size={14} /></button>
          </span>}
          {(action.status === "stale" || action.status === "unavailable") && <CircleAlert size={14} aria-hidden="true" />}
        </li>)}</ul>
        {pending.length > 1 && <button className="button button-primary" type="button" disabled={!chosen.length || confirm.isPending}
          onClick={() => confirm.mutate({ planId: plan.id, actionIds: chosen.map((action) => action.id) })}>
          {confirm.isPending ? "正在执行…" : `确认所选（${chosen.length}）`}
        </button>}
        {confirm.isError && <p className="error" role="alert">执行未完成；已提交的单项会保留结果，可刷新后重试剩余项目。</p>}
        <small>方案有效期至 {new Date(plan.expires_at).toLocaleDateString()}</small>
      </article>;
    })}
    </details>
  </section>;
}
