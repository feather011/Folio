from argparse import ArgumentParser
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from uuid import UUID

import uvicorn

from folio.knowledge import build_engine
from folio.main import create_app
from tests.db import migrate


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("mode", choices=("demo", "workspace"), nargs="?", default="demo")
    parser.add_argument("port", type=int, nargs="?", default=8011)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="folio-e2e-") as directory:
        database = f"sqlite:///{(Path(directory) / 'folio.sqlite3').as_posix()}"
        if (options.mode == "workspace"
                and os.getenv("FOLIO_E2E_PROJECT") == "workspace-v2"
                and os.getenv("FOLIO_E2E_RUNTIME_TESTMODEL") == "1"):
            from tests.legacy_session_fixture import seed_legacy_context_session

            migrate(database, "0016")
            owner_id = UUID(os.environ["FOLIO_LOCAL_OWNER_ID"])
            seed_engine = build_engine(database)
            try:
                seed_legacy_context_session(seed_engine, owner_id)
            finally:
                seed_engine.dispose()
            migrate(database, "head")
        else:
            migrate(database)
        if options.mode == "workspace" and os.getenv("FOLIO_E2E_RUNTIME_SCENARIO") == "curator-live":
            # Real-provider product acceptance uses only generated, disposable
            # SQLite data; nothing is copied from a user's Workspace.
            from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
            from folio.workspaces import WorkspaceService

            owner_id = UUID(os.environ["FOLIO_LOCAL_OWNER_ID"])
            seed_engine = build_engine(database)
            workspace = WorkspaceService(seed_engine).ensure_default(owner_id)
            tree = KnowledgeTreeService(seed_engine)
            notes = (
                ("检索索引与版本", "检索索引需要绑定不可变正文版本。页面发生编辑时，旧版本的候选不应继续返回。"),
                ("引用来源的定位", "可靠的知识引用应记录页面和正文版本，必要时定位到原始区块，并能在资料更新后回看捕获版本。"),
                ("咖啡手冲记录", "手冲咖啡时先润湿滤纸，再用稳定水流分段注水，并记录粉水比例。"),
            )
            for index, (title, body) in enumerate(notes):
                page = tree.create_node(owner_id, workspace.id, NodeCreate(kind="page", title=title))
                tree.save_page(owner_id, workspace.id, page.id, PageEdit(version=1, blocks=[{
                    "id": f"curator-live-{index}", "type": "paragraph", "props": {}, "children": [],
                    "content": [{"type": "text", "text": body, "styles": {}}],
                }]))
            seed_engine.dispose()
        runtime = None
        if options.mode == "workspace" and os.getenv("FOLIO_E2E_RUNTIME_TESTMODEL") == "1":
            from pydantic_ai.models.test import TestModel

            from folio.agent_runtime.request_budget import RequestBudget
            from folio.agent_runtime.runtime_service import AgentRuntimeService

            class Counter:
                protocol_version = "isolated-e2e-testmodel"
                validated_model_id = "folio-e2e-testmodel"

                async def count(self, *_args):
                    return 10

            scenario = os.getenv("FOLIO_E2E_RUNTIME_SCENARIO", "success")
            cancel_scenario = scenario == "cancel"
            failure_scenario = scenario == "failure"

            model_factory = lambda: TestModel(
                call_tools=["browse_knowledge_tree"] if cancel_scenario or failure_scenario else [],
                model_name="folio-e2e-testmodel",
                # 普通 Research 使用内联引用输出；空引用无需携带旧版 citations 字段。
                custom_output_args={"text": "隔离的 Folio Runtime 已完成这次运行。"},
            )

            if scenario == "curator-inspection":
                model_factory = lambda: TestModel(
                    call_tools=["inspect_knowledge"],
                    model_name="folio-e2e-testmodel",
                    custom_output_text="我检查了本次授权范围，并列出可直接核对的知识库问题。",
                )

            if scenario == "curator-plan-review":
                from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
                from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
                from folio.workspaces import WorkspaceService

                owner_id = UUID(os.environ["FOLIO_LOCAL_OWNER_ID"])
                seed_engine = build_engine(database)
                workspace = WorkspaceService(seed_engine).ensure_default(owner_id)
                tree = KnowledgeTreeService(seed_engine)
                page = tree.create_node(owner_id, workspace.id,
                                        NodeCreate(kind="page", title="Curator review target"))
                tree.save_page(owner_id, workspace.id, page.id, PageEdit(version=1, blocks=[{
                    "id": "curator-review-source", "type": "paragraph", "props": {}, "children": [],
                    "content": [{"type": "text", "text": "这篇笔记记录了可追溯的知识整理过程。", "styles": {}}],
                }]))

                class CuratorPlanReviewTestModel(TestModel):
                    """Read a real isolated Page, stage one metadata action, then answer."""

                    def __init__(self):
                        super().__init__(call_tools=[], model_name="folio-e2e-testmodel")

                    def _request(self, messages, model_settings, parameters):
                        start = max((index for index, message in enumerate(messages)
                                     if any(isinstance(part, UserPromptPart) for part in message.parts)), default=0)
                        returns = [part for message in messages[start:] for part in message.parts
                                   if isinstance(part, ToolReturnPart)]
                        page_read = next((part for part in returns if part.tool_name == "read_page"), None)
                        if page_read is None:
                            return ModelResponse([ToolCallPart("read_page", {"page_id": str(page.id)})])
                        source_id = page_read.content["source_id"]
                        staged = next((part for part in returns if part.tool_name == "stage_curation_plan"), None)
                        if staged is None:
                            return ModelResponse([ToolCallPart("stage_curation_plan", {
                                "summary": "为整理目标添加主题标签",
                                "actions": [{"action_type": "set_tag", "target_id": str(page.id),
                                             "source_ids": [source_id], "value": "curator-reviewed",
                                             "present": True}],
                            })])
                        # 已有候选时，回执只依据真实方案，即使模型文字声称没有方案。
                        return ModelResponse([TextPart("没有方案可审核。")])

                model_factory = CuratorPlanReviewTestModel
                seed_engine.dispose()

            if scenario == "curator-organization":
                from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
                from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit
                from folio.page_links import PageLinkRow
                from folio.workspace_tags import TagName
                from folio.workspaces import WorkspaceService
                from sqlalchemy.orm import Session

                owner_id = UUID(os.environ["FOLIO_LOCAL_OWNER_ID"])
                seed_engine = build_engine(database)
                workspace = WorkspaceService(seed_engine).ensure_default(owner_id)
                tree = KnowledgeTreeService(seed_engine)
                first = tree.create_node(owner_id, workspace.id, NodeCreate(kind="page", title="Curator Topic A"))
                second = tree.create_node(owner_id, workspace.id, NodeCreate(kind="page", title="Curator Topic B"))
                unavailable = tree.create_node(owner_id, workspace.id,
                                               NodeCreate(kind="page", title="Curator Former Restricted Page"))
                tree.save_page(owner_id, workspace.id, first.id, PageEdit(version=1, blocks=[{
                    "id": "cur-topic-a", "type": "paragraph", "props": {}, "children": [],
                    "content": [{"type": "text", "text": "检索投影将页面内容拆成可追溯的来源片段。", "styles": {}}],
                }]))
                tree.save_page(owner_id, workspace.id, second.id, PageEdit(version=1, blocks=[{
                    "id": "cur-topic-b", "type": "paragraph", "props": {}, "children": [],
                    "content": [{"type": "text", "text": "检索索引保留页面来源和版本定位。", "styles": {}}],
                }]))
                shared_tag = tree.write_tag(owner_id, workspace.id, TagName(name="retrieval"))
                for item in (first, second):
                    tree.set_page_tag(owner_id, workspace.id, item.id, shared_tag.id, True)
                with Session(seed_engine) as db, db.begin():
                    db.add(PageLinkRow(workspace_id=workspace.id, source_page_id=first.id,
                                       target_page_id=second.id))
                    db.add(PageLinkRow(workspace_id=workspace.id, source_page_id=first.id,
                                       target_page_id=unavailable.id))
                delete_preview = tree.preview_delete(owner_id, workspace.id, unavailable.id, "subtree")
                tree.delete_node(owner_id, workspace.id, unavailable.id, "subtree", delete_preview.confirmation)

                class CuratorOrganizationTestModel(TestModel):
                    """Read exact Pages, stage one source-backed suggestion, then answer with a real citation."""

                    def __init__(self):
                        super().__init__(call_tools=[], model_name="folio-e2e-testmodel")

                    def _request(self, messages, model_settings, parameters):
                        start = max((index for index, message in enumerate(messages)
                                     if any(isinstance(part, UserPromptPart) for part in message.parts)), default=0)
                        returns = [part for message in messages[start:] for part in message.parts
                                   if isinstance(part, ToolReturnPart)]
                        comparison = next((part.content for part in returns
                                           if part.tool_name == "compare_pages"), None)
                        if comparison is None:
                            return ModelResponse([ToolCallPart("compare_pages", {
                                "page_ids": [str(first.id), str(second.id)],
                            })])
                        pages = comparison.get("pages", []) if isinstance(comparison, dict) else []
                        source_ids = [item["source_id"] for item in pages]
                        recommendation = next((part for part in returns
                                               if part.tool_name == "recommend_organization"), None)
                        if recommendation is None:
                            return ModelResponse([ToolCallPart("recommend_organization", {
                                "kind": "suggested_link",
                                "summary": "两篇已读资料都讨论检索索引，可考虑保留现有链接并作为同一主题查看。",
                                "source_ids": source_ids,
                            })])
                        citations = "".join(f"[[cite:{source_id}]]" for source_id in source_ids)
                        return ModelResponse([TextPart(
                            "两篇资料都讨论检索索引，并且目前已有页面链接和共享标签；这是基于资料内容的主题关联建议。"
                            + citations,
                        )])

                model_factory = CuratorOrganizationTestModel
                seed_engine.dispose()

            if scenario == "editing-scope":
                from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart

                class EditingScopeTestModel(TestModel):
                    """Exercise scoped search/read and return only a tool-issued source ID."""

                    def __init__(self):
                        super().__init__(call_tools=[], model_name="folio-e2e-testmodel")

                    def _request(self, messages, model_settings, parameters):
                        start = max((index for index, message in enumerate(messages)
                                     if any(isinstance(part, UserPromptPart) for part in message.parts)), default=0)
                        returns = [part for message in messages[start:] for part in message.parts
                                   if isinstance(part, ToolReturnPart)]
                        search = next((part.content for part in returns if part.tool_name == "search_keywords"), None)
                        if search is None:
                            return ModelResponse([ToolCallPart("search_keywords", {
                                "query": "V2 session changes preserve this draft",
                            })])
                        candidates = search.get("candidates", []) if isinstance(search, dict) else []
                        read = next((part.content for part in returns if part.tool_name == "read_page"), None)
                        if read is None:
                            if not candidates:
                                raise AssertionError("The isolated scoped search did not find its seeded Page.")
                            return ModelResponse([ToolCallPart("read_page", {
                                "page_id": candidates[0]["page_id"],
                            })])
                        if any(t.name == "replace_exact_page_text" for t in parameters.function_tools) and not any(
                                r.tool_name == "replace_exact_page_text" for r in returns):
                            return ModelResponse([ToolCallPart("replace_exact_page_text", {
                                "original_text": "preserve this draft", "replacement_text": "retain the original",
                            })])
                        output = parameters.output_tools[0]
                        text = "已读取当前授权范围内的页面，并按冻结版本完成回答。"
                        citation = {"anchor_key": "scoped-page", "offset_cp": 0,
                                    "source_ids": [read["source_id"]]}
                        result = {"text": text, "citations": [citation]}
                        properties = output.parameters_json_schema.get("properties", {})
                        if "outcome" in properties:
                            result.update({"outcome": "complete", "gaps": [], "conflicts": []})
                        return ModelResponse([ToolCallPart(output.name, result)])

                model_factory = EditingScopeTestModel

            if scenario == "web-research":
                from hashlib import sha256
                from time import time

                from folio.agent_runtime import web_research
                from folio.agent_runtime.web_research import ReadableWebPage, WebSearchHit
                from tests.research_model import web_research_model

                quote = "RSA02_EXTERNAL_READ_QUOTE"
                body = f"这是从隔离 HTML 读取的正文，其中包含可逐字核验的原文：{quote}。"

                class FixedFreeSearcher:
                    async def search(self, _query):
                        return "free-e2e", [WebSearchHit(
                            "free-e2e", "隔离网页证据", "https://public.example.test/research", "仅为未验证搜索线索",
                        )]

                class FixedSafeReader:
                    async def read(self, url):
                        return ReadableWebPage(
                            "隔离网页证据", url, url, body, sha256(body.encode("utf-8")).hexdigest(), time(),
                        )

                # These providers are injected only into this disposable E2E API
                # process. The browser still exercises the real Runtime, UoW and API.
                web_research.FreeWebSearch = FixedFreeSearcher
                web_research.SafeHtmlReader = FixedSafeReader
                model_factory = lambda: web_research_model(quote=quote)

            if scenario in {"closed-loop", "research"}:
                from sqlalchemy import select
                from sqlalchemy.orm import Session

                import folio.agent_runtime.source_ledger as source_ledger
                from folio.knowledge_tree import KnowledgeTreeService, NodeCreate, PageEdit, PageRevisionRow
                from folio.workspaces import WorkspaceService

                owner_id = UUID(os.environ["FOLIO_LOCAL_OWNER_ID"])
                seed_engine = build_engine(database)
                workspace = WorkspaceService(seed_engine).ensure_default(owner_id)
                tree = KnowledgeTreeService(seed_engine)
                page = tree.create_node(owner_id, workspace.id, NodeCreate(
                    kind="page", title="RTM 自动化验收资料",
                ))
                seeded_document = tree.save_page(owner_id, workspace.id, page.id, PageEdit(version=1, blocks=[{
                    "id": "rtm-closed-loop-source", "type": "paragraph", "props": {}, "children": [],
                    "content": [{"type": "text", "text": "RTM-01 deterministic retrieval citation anchor。索引使用事务意图和完整代次原子激活保持一致性，支持异步构建。",
                                 "styles": {}}],
                }]))
                if scenario == 'research':
                    other = tree.create_node(owner_id, workspace.id, NodeCreate(kind='page', title='索引冲突资料'))
                    tree.save_page(owner_id, workspace.id, other.id, PageEdit(version=1, blocks=[{
                        'id': 'conflict', 'type': 'paragraph', 'props': {}, 'children': [],
                        'content': [{'type': 'text', 'text': 'deterministic retrieval citation anchor 同步阻塞写入有利于实时性，另一篇资料支持异步索引。', 'styles': {}}]}]))
                with Session(seed_engine) as session:
                    revision_id = session.scalar(select(PageRevisionRow.revision_id).where(
                        PageRevisionRow.page_id == page.id, PageRevisionRow.revision == seeded_document.version,
                    ))
                # Source IDs are only deterministic inside this isolated E2E process so the
                # pinned TestModel can cite the service-created keyword result, never a model label.
                source_base = 9_100_000
                source_sequence = {"value": 0}

                def source_id():
                    source_sequence["value"] += 1
                    return UUID(int=source_base + source_sequence["value"])

                source_ledger.uuid4 = source_id
                original_init = source_ledger.SourceLedger.__init__

                def reset_source_sequence(self):
                    source_sequence["value"] = 0
                    original_init(self)

                source_ledger.SourceLedger.__init__ = reset_source_sequence

                class ClosedLoopTestModel(TestModel):
                    def __init__(self):
                        super().__init__(
                            call_tools="all",
                            model_name="folio-e2e-testmodel",
                            custom_output_args={
                                "text": "RTM-01 已核验资料并准备了可审核结果。",
                                "citations": [{
                                    "anchor_key": "verified-source", "offset_cp": 0,
                                    "source_ids": [str(UUID(int=source_base + 3))],
                                }],
                            },
                        )

                    def gen_tool_args(self, tool_def):
                        if tool_def.name == "read_page":
                            return {"page_id": str(page.id)}
                        if tool_def.name == "search_keywords":
                            return {"query": "deterministic retrieval citation anchor"}
                        if tool_def.name == "search_semantic":
                            return {"query": "查找自动化验收的资料来源"}
                        if tool_def.name == "create_evidence_candidate":
                            return {"source_id": str(UUID(int=source_base + 3)), "retention_basis": "cited"}
                        if tool_def.name == "create_page_proposal_candidate":
                            return {
                                "target_page_id": str(page.id), "base_revision_id": str(revision_id),
                                "blocks": [{
                                    "id": "rtm-proposal-candidate", "type": "paragraph", "props": {},
                                    "children": [], "content": [{"type": "text",
                                        "text": "RTM 自动化提案候选正文", "styles": {}}],
                                }],
                                # Editing now registers the separately frozen target Page in the
                                # Run SourceLedger before tool calls, so hard-coded sequence IDs
                                # are order-dependent. The target source is attached by the
                                # proposal adapter itself and remains the authorized basis here.
                                "source_ids": [],
                                "rationale": "仅用于隔离浏览器验收。",
                            }
                        return {}

                model_factory = ClosedLoopTestModel
                seed_engine.dispose()

            # Preserve the existing deterministic Editing/Curator fixtures while Research
            # now exercises actual strategy operations and validated state on the real API.
            from tests.research_model import research_model
            original_factory = model_factory

            def integrated_factory():
                original = original_factory()
                if scenario == "web-research":
                    return original
                request = original._request
                researcher = research_model(
                    query='deterministic retrieval citation anchor' if scenario in {'closed-loop', 'research'} else '索引',
                    report_text='RTM-01 已核验资料并准备了可审核结果。' if scenario == 'closed-loop'
                        else '隔离的 Folio Runtime 已完成这次运行。',
                    plan_decision='direct', semantic_probe=scenario == 'closed-loop',
                    model_name='folio-e2e-testmodel',
                )
                def dispatch(messages, settings, parameters):
                    properties = (parameters.output_tools[0].parameters_json_schema.get('properties', {})
                                  if parameters.output_tools else {})
                    if (scenario == "closed-loop" and any(
                            tool.name == "create_page_proposal_candidate" for tool in parameters.function_tools)):
                        from tests.research_model import editing_handoff_model
                        return editing_handoff_model(page.id)._request(messages, settings, parameters)
                    if scenario == "closed-loop" and any(
                            tool.name == "inspect_knowledge" for tool in parameters.function_tools):
                        from tests.research_model import curator_read_model
                        return curator_read_model(page.id)._request(messages, settings, parameters)
                    if (scenario == 'research' and 'outcome' not in properties and 'decision' not in properties
                            and 'external_quotes' not in properties):
                        from tests.research_model import editing_handoff_model
                        return editing_handoff_model(page.id)._request(messages, settings, parameters)
                    if scenario == 'research' and ('outcome' in properties or 'external_quotes' in properties):
                        from pydantic_ai.messages import UserPromptPart
                        prompt = next((str(p.content) for m in reversed(messages) for p in reversed(m.parts)
                                       if isinstance(p, UserPromptPart)), '')
                        variant = ('missing' if '缺失' in prompt else 'conflict' if '冲突' in prompt else
                                   'suggestion' if '推荐深入' in prompt else 'sufficient')
                        selected = research_model(variant=variant,
                            query='不存在的量化数据' if variant == 'missing' else 'deterministic retrieval citation anchor',
                            deep=any('Follow this research plan:' in (getattr(message, 'instructions', '') or '')
                                     for message in messages),
                            model_name='folio-e2e-testmodel')
                        return selected._request(messages, settings, parameters)
                    if ('decision' in properties or (scenario == "closed-loop" and 'external_quotes' in properties)
                            or ('outcome' in properties and not cancel_scenario and not failure_scenario)):
                        return researcher._request(messages, settings, parameters)
                    return request(messages, settings, parameters)
                original._request = dispatch
                return original

            runtime = AgentRuntimeService(
                build_engine(database),
                model_factory=integrated_factory,
                counter_factory=Counter,
                budget=RequestBudget(max_total_tokens=10_000, reserve_output_tokens=1_000,
                                     safety_margin_tokens=100),
            )
            if cancel_scenario:
                browse = runtime.gateway.browse

                def slow_browse(*args, **kwargs):
                    sleep(3)
                    return browse(*args, **kwargs)

                runtime.gateway.browse = slow_browse
            elif failure_scenario:
                def fail_browse(*_args, **_kwargs):
                    raise RuntimeError("isolated E2E tool failure")

                runtime.gateway.browse = fail_browse
        uvicorn.run(create_app(database, "mock", app_mode=options.mode, agent_runtime=runtime),
                    host="127.0.0.1", port=options.port)
