import { afterEach, describe, expect, it, vi } from "vitest";
import { workspaceRequest } from "./workspace-api";

afterEach(() => vi.unstubAllGlobals());

describe("workspace API errors", () => {
  it("keeps structured domain messages visible to the user", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      detail: { code: "preview_changed", message: "预览后资料发生变化，请重新检查。" },
    }), { status: 409, headers: { "Content-Type": "application/json" } })));

    await expect(workspaceRequest("token", "/test", { method: "POST", body: "{}" }))
      .rejects.toMatchObject({ status: 409, message: "预览后资料发生变化，请重新检查。" });
  });
});
