import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { EditingPlanNotice, ResearchActivity, runStatusLabel } from "./research-review";
import { readAgentEvents, createSessionChatAdapter } from "./agent-stream";

function stream(events: object[]) {
  const data = new TextEncoder().encode(events.map((event, i) => JSON.stringify({ schema_version: 1,
    run_id: "run", sequence: i + 1, payload: {}, ...event })).join("\n") + "\n");
  return new ReadableStream<Uint8Array<ArrayBuffer>>({ start(c) { c.enqueue(data); c.close(); } });
}

describe("Research product contract", () => {
  const plan = { goal: "整理一致性方案", dimensions: [
    { id: "private-dimension-1", objective: "分析事务边界", required: true },
    { id: "private-dimension-2", objective: "核对失败恢复", required: true },
  ], deliverable: "面向开发者的技术说明" };

  it("shows a compact, collapsed user-facing chapter plan and terminal Run state", () => {
    const html = renderToStaticMarkup(<EditingPlanNotice plan={plan} status="succeeded" progress={[
      { stage: "exploration", action: "assessment", dimension_id: "private-dimension-1", coverage: "covered" },
    ]} />);
    expect(html).toContain("文档计划");
    expect(html).toContain("已完成");
    expect(html).toContain("章节与任务清单");
    expect(html).toContain("分析事务边界");
    expect(html).not.toContain("open=\"\"");
    expect(html).not.toContain("private-dimension-1");
    expect(html).toContain("已覆盖");
  });

  it("translates durable Run states consistently after terminal outcomes", () => {
    expect(runStatusLabel("running")).toBe("正在执行");
    expect(runStatusLabel("recovering")).toBe("正在安全重试");
    expect(runStatusLabel("succeeded")).toBe("已完成");
    expect(runStatusLabel("partial")).toBe("部分完成 · 产物待审核");
    expect(runStatusLabel("failed")).toBe("未完成");
    expect(runStatusLabel("cancelled")).toBe("已取消");
  });

  it("renders actual coverage and partial status without fabricated percentages", () => {
    const html = renderToStaticMarkup(<ResearchActivity events={[
      { stage: "exploration", action: "assessment", dimension_id: "cost", coverage: "conflicted" },
      { stage: "synthesis", action: "stopped", outcome: "partial" },
    ]} status="failed" plan={{ goal: "比较方案", dimensions: [{ id: "cost", objective: "费用比较", required: true }], deliverable: "结论" }} />);
    expect(html).toContain("存在冲突"); expect(html).toContain("资料仍有缺口"); expect(html).not.toContain("%");
    expect(html).toContain("未完成");
    expect(html).not.toContain(">cost<");
    expect(html).not.toContain("open=\"\"");
  });
  it("consumes safe progress separately from answer text", async () => {
    const progress = vi.fn(); const answers = [];
    for await (const value of readAgentEvents(stream([
      { type: "research-progress", payload: { stage: "exploration", action: "search", source_count: 2 } },
      { type: "run-completed" },
    ]), undefined, progress)) answers.push(value);
    expect(progress).toHaveBeenCalledOnce(); expect(answers).toEqual([]);
  });
  it("shows safe bounded recovery status without emitting it as chat content", async () => {
    const states: string[] = []; const answers = [];
    for await (const value of readAgentEvents(stream([
      { type: "run-recovering", payload: { attempt: 1 } },
      { type: "run-recovery-completed", payload: { attempt: 1 } },
      { type: "run-completed" },
    ]), undefined, undefined, (state) => states.push(state))) answers.push(value);
    expect(states).toEqual(["recovering", "running"]);
    expect(answers).toEqual([]);
  });
  it("rejects recovery counters outside the bounded retry contract", async () => {
    const consume = async () => { for await (const _ of readAgentEvents(stream([
      { type: "run-recovering", payload: { attempt: 3 } },
    ]))) { /* consume */ } };
    await expect(consume()).rejects.toThrow("恢复状态事件无效");
  });
  it("rejects unknown raw progress fields", async () => {
    const consume = async () => { for await (const _ of readAgentEvents(stream([
      { type: "research-progress", payload: { stage: "exploration", action: "read", raw_body: "private" } },
    ]))) { /* consume */ } };
    await expect(consume()).rejects.toThrow("字段无效");
  });
  it("binds edited confirmation to the original prompt and server handle", async () => {
    const plan = { goal: "分析成本", dimensions: [{ id: "cost", objective: "成本", required: true }], deliverable: "简报" };
    const fetchMock = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({
      decision: "plan", handle: "handle", version: 1, plan,
    }))).mockResolvedValueOnce(new Response(stream([{ type: "run-completed" }])));
    vi.stubGlobal("fetch", fetchMock);
    try {
      const reviewPlan = vi.fn().mockResolvedValue({ action: "confirm", plan: { ...plan, goal: "调整后的目标" } });
      const onRunState = vi.fn();
      const adapter = createSessionChatAdapter({ base: "/workspaces/w/sessions/s", token: "test", reviewPlan, onRunState });
      const run = adapter.run as (input: never) => AsyncGenerator<unknown>;
      for await (const _ of run({ messages: [{ role: "user", content: [{ type: "text", text: "原始请求" }] }],
        abortSignal: new AbortController().signal } as never)) { /* consume */ }
      expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toMatchObject({ prompt: "原始请求", plan_handle: "handle",
        plan_action: "confirm", plan: { goal: "调整后的目标" } });
      expect(onRunState).toHaveBeenLastCalledWith("succeeded");
      expect(onRunState).toHaveBeenCalledWith("running");
    } finally { vi.unstubAllGlobals(); }
  });

  it("marks a failed preparation as terminal instead of leaving the Run active", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      detail: { message: "预算配置无效。" },
    }), { status: 422 }));
    vi.stubGlobal("fetch", fetchMock);
    try {
      const onRunState = vi.fn();
      const adapter = createSessionChatAdapter({ base: "/workspaces/w/sessions/s", token: "test", onRunState });
      const run = adapter.run as (input: never) => AsyncGenerator<unknown>;
      const consume = async () => { for await (const _ of run({
        messages: [{ role: "user", content: [{ type: "text", text: "整理方案" }] }],
        abortSignal: new AbortController().signal,
      } as never)) { /* consume */ } };
      await expect(consume()).rejects.toThrow("预算配置无效");
      expect(onRunState).toHaveBeenLastCalledWith("failed");
    } finally { vi.unstubAllGlobals(); }
  });
});
