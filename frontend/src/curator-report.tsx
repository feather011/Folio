import { ArrowUpRight, CircleAlert, SearchCheck } from "lucide-react";

export type CuratorInspectionView = {
  coverage: { status: "complete" | "partial" | "unavailable"; scope_page_count: number;
    inspected_page_count: number; unavailable_page_count: number; stop_reason: string };
  findings: { finding_id: string; kind: string; basis: "deterministic" | "model_inference";
    rule_id: string | null; summary: string; affected_count: number | null;
    sources: { page_id: string; revision_id: string; revision_number: number; source_id: string }[] }[];
  omitted_finding_count: number;
  scope_page_count: number;
};

const findingLabels: Record<string, string> = {
  untagged_page: "未添加标签", orphan_page: "未建立页面链接", broken_link: "失效链接",
  repeated_title: "重复标题", exact_duplicate: "正文重复候选", tree_anomaly: "目录结构异常",
  topic_cluster: "主题分类建议", similar_pages: "相似页面", suggested_tag: "标签建议",
  suggested_folder: "目录建议", suggested_link: "关联建议", coverage_gap: "覆盖缺口",
  conflicting_content: "内容观点冲突",
};
const stopReasonLabels: Record<string, string> = {
  page_limit: "达到单次扫描页数上限", finding_limit: "发现项数量较多，报告已截取",
  time_budget: "达到扫描时间上限", token_budget: "达到运行资源上限",
  authorization_changed: "部分资料在扫描期间变为不可用", service_failure: "扫描服务未能完成",
};

export function parseCuratorInspection(value: unknown): CuratorInspectionView | null {
  if (!value || typeof value !== "object") return null;
  const item = value as Record<string, unknown>;
  if (!item.coverage || typeof item.coverage !== "object" || !Array.isArray(item.findings)) return null;
  const coverage = item.coverage as Record<string, unknown>;
  if (!(["complete", "partial", "unavailable"].includes(String(coverage.status)) &&
      Number.isInteger(coverage.scope_page_count) && Number.isInteger(coverage.inspected_page_count) &&
      Number.isInteger(coverage.unavailable_page_count) && typeof coverage.stop_reason === "string")) return null;
  if (!item.findings.every((finding) => {
    if (!finding || typeof finding !== "object") return false;
    const candidate = finding as Record<string, unknown>;
    return typeof candidate.finding_id === "string" && typeof candidate.kind === "string" &&
      typeof candidate.summary === "string" && Array.isArray(candidate.sources) &&
      candidate.sources.every((source) => !!source && typeof source === "object" &&
        typeof (source as Record<string, unknown>).page_id === "string" &&
        typeof (source as Record<string, unknown>).revision_id === "string" &&
        Number.isInteger((source as Record<string, unknown>).revision_number));
  })) return null;
  return {
    coverage: coverage as CuratorInspectionView["coverage"],
    findings: item.findings as CuratorInspectionView["findings"],
    omitted_finding_count: Number.isInteger(item.omitted_finding_count) ? Number(item.omitted_finding_count) : 0,
    scope_page_count: Number.isInteger(item.scope_page_count) ? Number(item.scope_page_count) : Number(coverage.scope_page_count),
  };
}

export function CuratorInspectionReport({ value, labelFor, onOpenPage }: {
  value: unknown; labelFor: (pageId: string) => string; onOpenPage: (pageId: string) => void;
}) {
  const report = parseCuratorInspection(value);
  if (!report) return <p className="curator-inspection-error" role="status">巡检报告暂时无法展示，请重试本次巡检。</p>;
  const { coverage } = report;
  return <section className="curator-inspection-report" aria-label="知识巡检报告" data-testid="curator-inspection-report">
    <header>
      {coverage.status === "complete" ? <SearchCheck size={16} aria-hidden="true" />
        : <CircleAlert size={16} aria-hidden="true" />}
      <strong>{coverage.status === "complete" ? "巡检完成" : coverage.status === "partial" ? "巡检未覆盖全部范围" : "巡检结果不可用"}</strong>
      <small>{coverage.inspected_page_count}/{coverage.scope_page_count} 篇已检查</small>
    </header>
    <p>结构检查不代表已阅读全文或完成语义分析。</p>
    {coverage.unavailable_page_count > 0 && <p role="status">{coverage.unavailable_page_count} 篇资料当前不可用，未读取其内容。</p>}
    {!report.findings.length && coverage.status === "complete" && <p>在本次扫描范围内没有发现需要处理的问题。</p>}
    {!!report.findings.length && <ul>{report.findings.map((finding) => <li key={finding.finding_id}>
      <div><strong>{findingLabels[finding.kind] ?? "知识发现"}</strong>
        {finding.affected_count && finding.affected_count > finding.sources.length && <small> · 共 {finding.affected_count} 篇</small>}</div>
      <p>{finding.summary}</p>
      <div className="curator-inspection-sources">{finding.sources.map((source) => <button type="button"
        key={`${finding.finding_id}-${source.page_id}`} onClick={() => onOpenPage(source.page_id)}
        aria-label={`打开 ${labelFor(source.page_id)}，版本 ${source.revision_number}`}>
        <span>{labelFor(source.page_id)}</span><small>v{source.revision_number}</small><ArrowUpRight size={13} aria-hidden="true" />
      </button>)}</div>
      {finding.basis === "model_inference" && <small>模型建议 · 需要人工判断</small>}
    </li>)}</ul>}
    {report.omitted_finding_count > 0 && <p role="status">另有 {report.omitted_finding_count} 项发现未在本次报告中展示。</p>}
    {coverage.status !== "complete" && <small>停止原因：{stopReasonLabels[coverage.stop_reason] ?? "扫描未完成"}</small>}
  </section>;
}
