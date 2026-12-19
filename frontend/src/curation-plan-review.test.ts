import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { curationActionLabel, parseCurationPlans, renderCurationPlanActivity } from "./curation-plan-review";

describe("Curator plan review response contract", () => {
  it("does not expose a review action for a tool result before durable commit", () => {
    const html = renderToStaticMarkup(renderCurationPlanActivity({ curation_plan: { plan_id: "candidate-1" } }));
    expect(html).toContain("运行成功后");
    expect(html).not.toContain("<button");
    expect(html).not.toContain("已生成");
    expect(renderToStaticMarkup(renderCurationPlanActivity({ status: "error" }))).toContain("状态暂不可用");
  });
  const plan = [{ id: "plan-1", summary: "给主题页面添加标签", status: "pending", expires_at: "2026-12-20T00:00:00Z",
    actions: [{ id: "action-1", action_type: "set_tag", target_id: "page-1",
      operation: { tag_name: "retrieval", present: true }, status: "pending", result_code: null,
      current_target_title: "检索笔记", destination_title: null }] }];

  it("accepts reviewable actions and renders a user-facing operation", () => {
    const result = parseCurationPlans(plan);
    expect(result).not.toBeNull();
    expect(curationActionLabel(result![0].actions[0])).toBe("添加标签「retrieval」");
  });

  it("rejects unknown states and malformed actions rather than silently hiding them", () => {
    expect(parseCurationPlans([{ ...plan[0], status: "running" }])).toBeNull();
    expect(parseCurationPlans([{ ...plan[0], actions: [{ ...plan[0].actions[0], status: "applied-ish" }] }])).toBeNull();
    expect(parseCurationPlans({ plans: plan })).toBeNull();
  });
});
