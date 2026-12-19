export function searchState(current: string, settled: string, failed: boolean, resultCount?: number, tagId = "") {
  if (!current && !tagId) return "idle";
  if (current !== settled) return "loading";
  if (failed) return "error";
  if (resultCount === undefined) return "loading";
  return resultCount ? "results" : "empty";
}

export function searchParams(keyword: string, tagId: string) {
  const params = new URLSearchParams();
  if (keyword) params.set("q", keyword);
  if (tagId) params.set("tag_id", tagId);
  return params;
}
