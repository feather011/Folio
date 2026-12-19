import { expect, it, vi } from "vitest";
import { createSessionChatAdapter, streamContent } from "./agent-stream";

it('cancels the exact admitted Run when the user stops before its response arrives', async () => {
  let finishAdmission!: (response: Response) => void;
  let admissionStarted!: () => void;
  const started = new Promise<void>((resolve) => { admissionStarted = resolve; });
  const pending = new Promise<Response>((resolve) => { finishAdmission = resolve; });
  const fetchMock = vi.fn((url: string) => {
    if (url.endsWith('/prepare')) return Promise.resolve(Response.json({ decision: 'direct', handle: null }));
    if (url.endsWith('/stream')) { admissionStarted(); return pending; }
    return Promise.resolve(Response.json({ cancelled: true }));
  });
  vi.stubGlobal('fetch', fetchMock);
  try {
    const abort = new AbortController();
    const adapter = createSessionChatAdapter({ base: '/w/s', token: 'test' });
    const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
    const result = run({ messages: [{ role: 'user', content: [{ type: 'text', text: '问题' }] }],
      abortSignal: abort.signal } as never).next();
    await started;
    abort.abort();
    finishAdmission(new Response('', { status: 200, headers: { 'X-Folio-Run-Id': 'run-1' } }));
    await expect(result).rejects.toMatchObject({ name: 'AbortError' });
    await vi.waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url.endsWith('/runs/run-1/cancel'))).toBe(true));
  } finally { vi.unstubAllGlobals(); }
});

it("surfaces a durable partial candidate as a distinct non-success terminal state", async () => {
  const terminal = vi.fn();
  const state = vi.fn();
  const snapshots = [];
  for await (const snapshot of streamContent(byteStream(
    { type: "text-delta", payload: { item_id: "partial-receipt", delta: "产物待审核" } },
    { type: "run-partial" },
  ), terminal, undefined, new Map(), state)) snapshots.push(snapshot);
  expect(snapshots.at(-1)?.content).toMatchObject([{ type: "text", text: "产物待审核" }]);
  expect(terminal).toHaveBeenCalledWith("run-partial");
  expect(state).toHaveBeenCalledWith("partial");
});

function byteStream(...events: object[]) {
  const content = new TextEncoder().encode(events.map((event, index) => `${JSON.stringify({
    schema_version: 1, run_id: "run-1", sequence: index + 1, payload: {}, ...event,
  })}\n`).join(""));
  return new ReadableStream<Uint8Array<ArrayBuffer>>({
    start(controller) {
      // Each byte is separate so UTF-8 code points and NDJSON lines cross chunks.
      for (const byte of content) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
}

async function collect(stream: ReturnType<typeof byteStream>) {
  const snapshots = [];
  for await (const snapshot of streamContent(stream)) snapshots.push(snapshot);
  return snapshots;
}

it("reattaches an interrupted stream without cancelling the Run", async () => {
  const calls: string[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input); calls.push(url);
    if (url.endsWith('/research/prepare')) return Response.json({ decision: 'direct', handle: null });
    if (url.endsWith('/runs/stream')) return new Response(byteStream({ type: 'tool-started',
      payload: { call_id: 'c1', name: 'read_page', args: {} } }),
      { headers: { 'X-Folio-Run-Id': 'run-1' } });
    if (url.endsWith('/runs/run-1/events')) return new Response(byteStream({ type: 'run-completed' }));
    return Response.json({ run_id: 'run-1', status: 'running' });
  });
  vi.stubGlobal('fetch', fetchMock);
  try {
    const terminal = vi.fn();
    const adapter = createSessionChatAdapter({ base: '/w/s', token: 'test', onTerminal: terminal });
    const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
    for await (const _ of run({ messages: [{ role: 'user', content: [{ type: 'text', text: '问题' }] }],
      abortSignal: new AbortController().signal } as never)) { /* consume */ }
    expect(calls.some((url) => url.endsWith('/runs/run-1/events'))).toBe(true);
    expect(calls.some((url) => url.endsWith('/cancel'))).toBe(false);
    expect(terminal).toHaveBeenCalledWith('run-completed');
  } finally { vi.unstubAllGlobals(); }
});

it('preserves already delivered text and tool activity across a reconnect', async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith('/research/prepare')) return Response.json({ decision: 'direct', handle: null });
    if (url.endsWith('/runs/stream')) return new Response(byteStream(
      { type: 'tool-started', payload: { call_id: 'c1', name: 'read_page', args: {} } },
      { type: 'text-delta', payload: { item_id: 'm1', delta: '前半' } },
    ), { headers: { 'X-Folio-Run-Id': 'run-1' } });
    if (url.endsWith('/runs/run-1/events')) return new Response(byteStream(
      { type: 'text-delta', payload: { item_id: 'm1', delta: '后半' } },
      { type: 'run-completed' },
    ));
    throw new Error('unexpected request');
  });
  vi.stubGlobal('fetch', fetchMock);
  try {
    const adapter = createSessionChatAdapter({ base: '/w/s', token: 'test' });
    const run = adapter.run as (options: never) => AsyncGenerator<{content: unknown[]}>;
    const snapshots = [];
    for await (const snapshot of run({ messages: [{ role: 'user', content: [{ type: 'text', text: '问题' }] }],
      abortSignal: new AbortController().signal } as never)) snapshots.push(snapshot);
    expect(snapshots.at(-1)?.content).toMatchObject([
      { type: 'tool-call', toolCallId: 'c1' }, { type: 'text', text: '前半后半' },
    ]);
  } finally { vi.unstubAllGlobals(); }
});

it("retains tool results and cumulative Unicode text across chunks", async () => {
  const result = { note_id: "sample", title: "示例", version: 2 };
  const snapshots = await collect(byteStream(
    { type: "tool-started", payload: { call_id: "c1", name: "read_sample_note", args: {} } },
    { type: "tool-completed", payload: { call_id: "c1", result } },
    { type: "text-delta", payload: { item_id: "m1", delta: "笔记" } },
    { type: "text-delta", payload: { item_id: "m1", delta: "已读取" } },
    { type: "run-completed" },
  ));
  expect(snapshots).toHaveLength(4);
  expect(snapshots[0].content[0]).not.toHaveProperty("result");
  expect(snapshots[3].content).toMatchObject([
    { type: "tool-call", toolCallId: "c1", result },
    { type: "text", text: "笔记已读取" },
  ]);
});

it("replaces provisional prose with the structured final answer while retaining tool activity", async () => {
  const snapshots = await collect(byteStream(
    { type: "text-delta", payload: { item_id: "m1", delta: "先查看资料。" } },
    { type: "tool-started", payload: { call_id: "c1", name: "read_sample_note", args: {} } },
    { type: "tool-completed", payload: { call_id: "c1", result: { status: "completed" } } },
    { type: "text-delta", payload: { item_id: "final-answer", delta: "整理完成。" } },
    { type: "run-completed" },
  ));
  expect(snapshots.at(-1)?.content).toMatchObject([
    { type: "tool-call", toolCallId: "c1" },
    { type: "text", text: "整理完成。" },
  ]);
});

it("detects a dropped stream and forwards server errors", async () => {
  await expect(collect(byteStream({ type: "text-delta", payload: { item_id: "m1", delta: "片段" } })))
    .rejects.toThrow("Agent 连接提前关闭");
  await expect(collect(byteStream({ type: "run-failed", payload: { message: "internal" } })))
    .rejects.toThrow("Agent 运行中断");
});

it("rejects a result without the originating call", async () => {
  await expect(collect(byteStream({ type: "tool-completed", payload: { call_id: "unknown", result: {} } })))
    .rejects.toThrow("找不到工具结果对应的调用");
});

it("rejects wrong event sequence and unknown schema versions", async () => {
  await expect(collect(byteStream(
    { type: "text-delta", payload: { item_id: "m", delta: "x" }, sequence: 2 },
  ))).rejects.toThrow("事件顺序");
  await expect(collect(byteStream(
    { type: "run-completed", schema_version: 2 },
  ))).rejects.toThrow("版本或结构无效");
});

it("accepts web search progress with transient candidate counts", async () => {
  const progress: unknown[] = [];
  const snapshots = [];
  for await (const snapshot of streamContent(byteStream(
    { type: "research-progress", payload: { stage: "exploration", action: "search",
      dimension_id: "web", method: "web", source_count: 0, candidate_count: 1 } },
    { type: "run-completed" },
  ), undefined, (event) => progress.push(event))) snapshots.push(snapshot);
  expect(progress).toMatchObject([{ action: "search", source_count: 0, candidate_count: 1 }]);
  expect(snapshots).toEqual([]);
});

it("accepts a recoverable rejected-assessment progress event without dropping the Run stream", async () => {
  const progress: unknown[] = [];
  const snapshots = [];
  for await (const snapshot of streamContent(byteStream(
    { type: "research-progress", payload: { stage: "exploration", action: "assessment-rejected", attempt: 1 } },
    { type: "research-progress", payload: { stage: "synthesis", action: "stopped", outcome: "partial" } },
    { type: "run-completed" },
  ), undefined, (event) => progress.push(event))) snapshots.push(snapshot);
  expect(progress).toMatchObject([
    { stage: "exploration", action: "assessment-rejected", attempt: 1 },
    { stage: "synthesis", action: "stopped", outcome: "partial" },
  ]);
  expect(snapshots).toEqual([]);
});

it("sends only explicitly selected transient inputs with the current Run request", async () => {
  const runId = crypto.randomUUID();
  const wire = new TextEncoder().encode(`${JSON.stringify({
    schema_version: 1, run_id: runId, sequence: 1, type: "run-completed", payload: {},
  })}\n`);
  const fetchMock = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ decision: 'direct', handle: null }),
    { status: 200, headers: { 'Content-Type': 'application/json' } })).mockResolvedValue(new Response(new ReadableStream({
    start(controller) { controller.enqueue(wire); controller.close(); },
  }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  const adapter = createSessionChatAdapter({
    base: "/workspaces/workspace/sessions/session", token: "test",
    transientInputs: [{ kind: "pasted_text", text: "仅本次运行" }],
    editScope: "selection", editableTargetPageId: "editable-page-id",
    editableAnchor: { page_id: "editable-page-id", revision_number: 4, kind: "selection", segments: [{
      block_path: [0], block_id: "block-1", text_path: ["content", 0, "text"], start_cp: 2, end_cp: 4,
      expected_text: "🙂", expected_hash: "expected-hash",
    }] },
  });
  const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
  for await (const _ of run({
    messages: [{ role: "user", content: [{ type: "text", text: "问题" }] }] as never,
    abortSignal: new AbortController().signal,
  } as never)) { /* consume the terminal event */ }
  const prepared = JSON.parse(fetchMock.mock.calls[0][1].body as string);
  const body = JSON.parse(fetchMock.mock.calls[1][1].body as string);
  expect(prepared).toMatchObject({ editable_target_page_id: "editable-page-id",
    edit_scope: "selection", editable_anchor: { revision_number: 4, segments: [{ expected_text: "🙂" }] } });
  expect(body).toMatchObject({ prompt: "问题", editable_target_page_id: "editable-page-id",
    edit_scope: "selection", editable_anchor: { revision_number: 4, segments: [{ expected_text: "🙂" }] },
    transient_inputs: [{ kind: "pasted_text", text: "仅本次运行" }] });
  vi.unstubAllGlobals();
});

it("does not consume an Editing preparation when the grant changed", async () => {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ decision: "direct", handle: "stale" }));
  vi.stubGlobal("fetch", fetchMock);
  try {
    const adapter = createSessionChatAdapter({
      base: "/test", token: "test", editableTargetPageId: "page", editScope: "whole", isEditCurrent: () => false,
    });
    const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
    await expect(run({
      messages: [{ role: "user", content: [{ type: "text", text: "改写" }] }],
      abortSignal: new AbortController().signal,
    } as never).next()).rejects.toThrow("编辑范围或目标已变化");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  } finally {
    vi.unstubAllGlobals();
  }
});

it("blocks an Editing Run before any API request while the target has an unsaved draft", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  const adapter = createSessionChatAdapter({
    base: "/workspaces/workspace/sessions/session", token: "test",
    editableTargetPageId: "page-with-draft", editingBlocked: true,
  });
  const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
  await expect(async () => {
    for await (const _ of run({
      messages: [{ role: "user", content: [{ type: "text", text: "改写页面" }] }] as never,
      abortSignal: new AbortController().signal,
    } as never)) { /* no API call is permitted */ }
  }).rejects.toThrow("未保存或仍在本机保存的草稿");
  expect(fetchMock).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

it("freezes the Research web toggle into the submitted Run request", async () => {
  const wire = new TextEncoder().encode(`${JSON.stringify({
    schema_version: 1, run_id: crypto.randomUUID(), sequence: 1, type: "run-completed", payload: {},
  })}\n`);
  const fetchMock = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ decision: 'direct', handle: null }),
    { status: 200, headers: { 'Content-Type': 'application/json' } })).mockResolvedValue(new Response(new ReadableStream({
    start(controller) { controller.enqueue(wire); controller.close(); },
  }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  const adapter = createSessionChatAdapter({
    base: "/workspaces/workspace/sessions/session", token: "test", webEnabled: false,
  });
  const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
  for await (const _ of run({
    messages: [{ role: "user", content: [{ type: "text", text: "问题" }] }] as never,
    abortSignal: new AbortController().signal,
  } as never)) { /* consume the terminal event */ }
  const body = JSON.parse(fetchMock.mock.calls[1][1].body as string);
  expect(body.web_enabled).toBe(false);
  vi.unstubAllGlobals();
});

it("requests an explicit plan only when deep research is selected", async () => {
  const wire = new TextEncoder().encode(`${JSON.stringify({
    schema_version: 1, run_id: crypto.randomUUID(), sequence: 1, type: "run-completed", payload: {},
  })}\n`);
  const fetchMock = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ decision: 'direct', handle: null }),
    { status: 200, headers: { 'Content-Type': 'application/json' } })).mockResolvedValue(new Response(new ReadableStream({
    start(controller) { controller.enqueue(wire); controller.close(); },
  }), { status: 200 }));
  vi.stubGlobal('fetch', fetchMock);
  const adapter = createSessionChatAdapter({ base: '/workspaces/w/sessions/s', token: 'test', researchDepth: 'deep' });
  const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
  for await (const _ of run({ messages: [{ role: 'user', content: [{ type: 'text', text: '研究' }] }] as never,
    abortSignal: new AbortController().signal } as never)) { /* consume */ }
  expect(JSON.parse(fetchMock.mock.calls[0][1].body as string)).toMatchObject({ preference: 'plan' });
  vi.unstubAllGlobals();
});

it("shows an Editing plan and starts it without pausing for plan approval", async () => {
  const wire = new TextEncoder().encode(`${JSON.stringify({
    schema_version: 1, run_id: crypto.randomUUID(), sequence: 1, type: "run-completed", payload: {},
  })}\n`);
  const plan = { goal: "比较检索方案", dimensions: [{ id: "quality", objective: "评估检索质量", required: true }],
    deliverable: "分节说明" };
  const fetchMock = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({
    decision: "plan", auto_continue: true, handle: "plan-1", version: 1, plan,
  }), { status: 200, headers: { "Content-Type": "application/json" } })).mockResolvedValue(new Response(new ReadableStream({
    start(controller) { controller.enqueue(wire); controller.close(); },
  }), { status: 200 }));
  const onEditingPlan = vi.fn();
  const reviewPlan = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  const adapter = createSessionChatAdapter({
    base: "/workspaces/workspace/sessions/session", token: "test", onEditingPlan, reviewPlan,
  });
  const run = adapter.run as (options: never) => AsyncGenerator<unknown>;
  for await (const _ of run({
    messages: [{ role: "user", content: [{ type: "text", text: "撰写多章节检索方案比较" }] }] as never,
    abortSignal: new AbortController().signal,
  } as never)) { /* consume the terminal event */ }
  const body = JSON.parse(fetchMock.mock.calls[1][1].body as string);
  expect(onEditingPlan).toHaveBeenCalledWith(plan);
  expect(reviewPlan).not.toHaveBeenCalled();
  expect(body).toMatchObject({ plan_handle: "plan-1", plan_action: "confirm", plan });
  vi.unstubAllGlobals();
});
