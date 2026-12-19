import { useCallback, useEffect, useRef, useState } from "react";
import type { PlanSelection, ResearchPlan, ResearchPreview, ResearchProgress } from "./agent-stream";

export type RunDisplayStatus = "preparing" | "running" | "recovering" | "committing" | "cancelling" | "succeeded" | "partial" | "failed" | "cancelled";

export function runStatusLabel(status: string): string {
  const labels: Record<string, string> = {
      created: "等待开始", preparing: "正在准备", running: "正在执行", recovering: "正在安全重试", committing: "正在保存结果",
    cancelling: "正在确认状态", succeeded: "已完成", partial: "部分完成 · 产物待审核", failed: "未完成", cancelled: "已取消",
  };
  return labels[status] ?? "状态未知";
}

const coverage: Record<string, string> = { covered: "已覆盖", conflicted: "存在冲突", partial: "仍有缺口", unsupported: "未找到依据" };

export function EditingPlanNotice({ plan, status, progress = [] }: {
  plan: ResearchPlan; status: RunDisplayStatus | "idle"; progress?: ResearchProgress[];
}) {
  const assessments = new Map(progress.filter((event) => event.action === "assessment" && event.dimension_id)
    .map((event) => [event.dimension_id!, event.coverage ?? ""]));
  return <details className="research-plan-review editing-plan-notice" aria-label="文档计划">
    <summary>
      <span className="editing-plan-kicker">文档计划</span>
      <span className={`run-status-chip run-status-${status}`} role="status">{status === "idle" ? "待执行" : runStatusLabel(status)}</span>
      <strong>{plan.goal}</strong>
      <small>{plan.dimensions.length} 个章节 · {plan.deliverable}</small>
    </summary>
    <div className="editing-plan-content">
      <ol aria-label="章节与任务清单">
        {plan.dimensions.map((dimension, index) => {
          const result = assessments.get(dimension.id);
          return <li key={dimension.id}>
            <span className="editing-plan-step">{index + 1}</span>
            <span className="editing-plan-task"><strong>{dimension.objective}</strong><small>
              {coverage[result ?? ""] ?? (dimension.required ? "待整理资料" : "可选内容")}
            </small></span>
          </li>;
        })}
      </ol>
      <p className="editing-plan-deliverable">交付：{plan.deliverable}</p>
    </div>
  </details>;
}

export function useResearchReview() {
  const [preview, setPreview] = useState<ResearchPreview | null>(null);
  const pending = useRef<{ resolve: (value: PlanSelection) => void; reject: (error: Error) => void } | null>(null);
  const reviewPlan = useCallback((value: ResearchPreview, signal: AbortSignal) => new Promise<PlanSelection>((resolve, reject) => {
    const abort = () => { pending.current = null; setPreview(null); reject(new Error("计划审核已取消。")); };
    if (signal.aborted) { abort(); return; }
    signal.addEventListener("abort", abort, { once: true });
    pending.current = {
      resolve: (selection) => { signal.removeEventListener("abort", abort); resolve(selection); },
      reject: (error) => { signal.removeEventListener("abort", abort); reject(error); },
    };
    setPreview(value);
  }), []);
  useEffect(() => () => { pending.current?.reject(new Error("计划审核已关闭。")); pending.current = null; }, []);
  const finish = (selection?: PlanSelection) => {
    if (selection) pending.current?.resolve(selection);
    else pending.current?.reject(new Error("计划审核已取消。"));
    pending.current = null; setPreview(null);
  };
  return { reviewPlan, view: preview && <ResearchReview key={preview.handle ?? "choice"} preview={preview} onFinish={finish} /> };
}

function ResearchReview({ preview, onFinish }: { preview: ResearchPreview; onFinish: (value?: PlanSelection) => void }) {
  const [plan, setPlan] = useState(preview.plan);
  const [editing, setEditing] = useState(false);
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(id); }, []);
  const expired = !!preview.expires_at && now >= Date.parse(preview.expires_at);
  const valid = !!plan?.goal.trim() && !!plan?.deliverable.trim() && plan.dimensions.every((d) => d.objective.trim());
  return <section className="research-plan-review" aria-label="研究计划审核">
    <header className="research-plan-heading">
      <h4>研究计划</h4>
      <p>确认后开始研究，不会修改知识库。</p>
      {preview.limits && <p>范围遵循本次 @ 资料设置，未指定时为有权访问的工作区。
        最多 {preview.limits.max_model_requests} 次模型请求、{preview.limits.max_tool_calls} 次工具调用，
        单次请求预算 {preview.limits.max_context_tokens} tokens，含输出预留。</p>}
    </header>
    {preview.decision === "choose" ? <>
      <div className="research-plan-fields">
        <p role="status">{preview.message ?? "请选择研究方式。"}</p>
      </div>
      <div className="research-plan-actions">
        <button className="button button-outline" onClick={() => onFinish({ action: "direct" })}>直接执行</button>
        <button className="button button-primary" onClick={() => onFinish({ action: "plan" })}>准备计划</button>
        <button className="button button-quiet" onClick={() => onFinish()}>取消计划</button>
      </div>
    </> : plan && <>
      <div className="research-plan-summary">
        <strong>{plan.goal}</strong>
        <ul aria-label="研究要点">
          {plan.dimensions.slice(0, 3).map((dimension) => <li key={dimension.id}>{dimension.objective}</li>)}
          {plan.dimensions.length > 3 && <li className="research-plan-more">还有 {plan.dimensions.length - 3} 项研究要点</li>}
        </ul>
        <small>{plan.dimensions.length} 项 · 交付：{plan.deliverable}</small>
      </div>
      <button type="button" className="research-plan-edit-toggle" aria-expanded={editing}
        onClick={() => setEditing((value) => !value)}>{editing ? "收起修改" : "调整计划"}</button>
      {editing && <div className="research-plan-fields">
        <label>研究目标<input aria-label="研究目标" value={plan.goal} maxLength={1000}
          onChange={(e) => setPlan({ ...plan, goal: e.target.value })} /></label>
        {plan.dimensions.map((d, index) => <label key={d.id}>维度 {index + 1}<input aria-label={`研究维度 ${index + 1}`}
          value={d.objective} maxLength={300} onChange={(e) => setPlan({ ...plan,
            dimensions: plan.dimensions.map((v, i) => i === index ? { ...v, objective: e.target.value } : v) })} /></label>)}
        <label>交付形式<input aria-label="研究交付形式" value={plan.deliverable} maxLength={300}
          onChange={(e) => setPlan({ ...plan, deliverable: e.target.value })} /></label>
      </div>}
      <div className="research-plan-expiry">
        <p className="muted">确认时会重新校验资料和会话依据。</p>
        {expired && <p role="alert">计划已过期，请取消后重新发送。</p>}
      </div>
      <div className="research-plan-actions">
        <button className="button button-primary" disabled={expired || !valid} onClick={() => onFinish({ action: "confirm", plan })}>确认并研究</button>
        <button className="button button-outline" disabled={expired || !valid} onClick={() => onFinish({ action: "skip", plan })}>跳过展示并执行</button>
        <button className="button button-quiet" onClick={() => onFinish()}>取消计划</button>
      </div>
    </>}
  </section>;
}

export function ResearchActivity({ events, plan, status }: {
  events: ResearchProgress[]; plan?: ResearchPlan | null; status: RunDisplayStatus | "idle";
}) {
  if (!events.length) return null;
  const latest = events.at(-1)!;
  const labelFor = (id?: string) => id ? plan?.dimensions.find((dimension) => dimension.id === id)?.objective ?? "新增研究方向" : "研究资料";
  const describe = (event: ResearchProgress) => event.action === "search" && event.method === "web_read" ? "已读取公开网页正文"
    : event.action === "search" ? `${event.method?.startsWith("web") ? "网页" : event.method === "semantic" ? "语义" : "关键词"}检索 · ${event.candidate_count ?? event.source_count ?? 0} 个候选来源`
      : event.action === "read" ? "已读取资料原文"
        : event.action === "assessment" ? `${labelFor(event.dimension_id)} · ${coverage[event.coverage ?? ""] ?? "已评估"}`
          : event.action === "assessment-rejected" ? `资料覆盖还需核对${event.attempt ? `（第 ${event.attempt} 次）` : ""}，继续补充研究`
          : event.action === "dimension-added" ? `补充方向 · ${labelFor(event.dimension_id)}`
            : `${event.outcome === "complete" ? "资料整理完成" : "资料仍有缺口"}，进入综合`;
  return <details className="research-activity" aria-label="研究进度">
    <summary><strong>研究进度</strong><span>{status === "idle" ? describe(latest) : runStatusLabel(status)} · {events.length} 项</span></summary>
    <ul>{events.slice(-8).map((event, index) => <li key={index}>{describe(event)}</li>)}</ul>
  </details>;
}
