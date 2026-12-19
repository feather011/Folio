import json
from collections import defaultdict
from typing import Annotated, Any
from uuid import UUID

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import ValidationError
from sqlalchemy import and_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .auth import LocalWorkspaceAuth, workspace_owner_dependency
from .knowledge_tree import KnowledgeItemNotFound, KnowledgeTreeService, PageRevisionRow, WorkspaceNodeRow, active_nodes
from .markdown_import import ApplyRequest, PreparedImport, PreviewRequest, apply_import, prepare_import
from .markdown_paths import CONVERTED_LIMIT, ENTRY_COUNT, FILE_COUNT, ZIP_LIMIT, TransferError, export_filename, export_paths
from .markdown_sources import ImportPackage, ImportStages, parse_files, parse_zip
from .page_links import page_link_counts
from .workspace_tags import PageTagRow, WorkspaceTagRow


def _export_page(path: str, title: str, tags: list[str], blocks: list[dict]) -> dict:
    header = yaml.safe_dump({"title": title, "tags": tags}, allow_unicode=True, sort_keys=False)
    return {"path": path, "front_matter": f"---\n{header}---\n\n", "blocks": blocks}


def _single_page_snapshot(service: KnowledgeTreeService, session: Session, workspace_id: UUID, page_id: UUID):
    page = service._require_page(session, workspace_id, page_id)
    blocks = service._require_revision(session, page_id, page.current_revision).blocks
    if len(json.dumps(blocks, ensure_ascii=False).encode("utf-8")) > CONVERTED_LIMIT:
        raise TransferError("已保存正文超出 Markdown 导出上限。", 413)
    tags = list(session.scalars(select(WorkspaceTagRow.name).join(PageTagRow, and_(
        WorkspaceTagRow.id == PageTagRow.tag_id, WorkspaceTagRow.workspace_id == PageTagRow.workspace_id,
    )).where(PageTagRow.workspace_id == workspace_id, PageTagRow.page_id == page_id).order_by(WorkspaceTagRow.name_key)))
    target_ids = set(page_link_counts(blocks)) - {page_id}
    targets = {str(identifier): title for identifier, title in session.execute(select(
        WorkspaceNodeRow.id, WorkspaceNodeRow.title,
    ).where(active_nodes(workspace_id), WorkspaceNodeRow.kind == "page", WorkspaceNodeRow.id.in_(target_ids)))} if target_ids else {}
    path = export_filename(page.title)
    return {
        "nodes": [{"id": page.id, "kind": "page", "path": path, "parent": None, "title": page.title}],
        "pages": [_export_page(path, page.title, tags, blocks)],
        "link_targets": targets,
    }


def export_snapshot(service: KnowledgeTreeService, owner_id: UUID, workspace_id: UUID, page_id: UUID | None):
    with Session(service.engine) as session, session.begin():
        workspace = service._require_workspace(session, owner_id, workspace_id, lock=True)
        if page_id is not None:
            return {"workspace_title": workspace.name, **_single_page_snapshot(service, session, workspace_id, page_id)}
        nodes = session.execute(select(
            WorkspaceNodeRow.id, WorkspaceNodeRow.parent_id, WorkspaceNodeRow.kind, WorkspaceNodeRow.title,
        ).where(active_nodes(workspace_id)).limit(ENTRY_COUNT + 1)).all()
        if len(nodes) > ENTRY_COUNT or sum(node.kind == "page" for node in nodes) > FILE_COUNT:
            raise TransferError("Workspace 节点数超出 Markdown 导出上限。", 413)
        paths = export_paths(nodes)
        tags = defaultdict(list)
        for tagged_page, name in session.execute(select(PageTagRow.page_id, WorkspaceTagRow.name).join(
            WorkspaceTagRow, and_(WorkspaceTagRow.id == PageTagRow.tag_id, WorkspaceTagRow.workspace_id == PageTagRow.workspace_id),
        ).where(PageTagRow.workspace_id == workspace_id).order_by(WorkspaceTagRow.name_key)):
            tags[tagged_page].append(name)
        pages = []
        total = 0
        for current_id, blocks in session.execute(select(WorkspaceNodeRow.id, PageRevisionRow.blocks).join(
            PageRevisionRow, and_(PageRevisionRow.page_id == WorkspaceNodeRow.id,
                                 PageRevisionRow.revision == WorkspaceNodeRow.current_revision),
        ).where(active_nodes(workspace_id), WorkspaceNodeRow.kind == "page").execution_options(yield_per=8)):
            total += len(json.dumps(blocks, ensure_ascii=False).encode("utf-8"))
            if total > CONVERTED_LIMIT:
                raise TransferError("已保存正文超出 Markdown 导出上限。", 413)
            node = paths[current_id]
            pages.append(_export_page(node.path, node.title, tags[current_id], blocks))
        expected = sum(node.kind == "page" for node in paths.values())
        if len(pages) != expected:
            raise TransferError("部分页面缺少已保存正文，无法生成完整导出。", 409)
        return {"workspace_title": workspace.name, "nodes": [
            {"id": node_id, **node.model_dump()} for node_id, node in paths.items()
        ], "pages": pages}


def markdown_router(engine: Engine, local_auth: LocalWorkspaceAuth | None) -> APIRouter:
    service = KnowledgeTreeService(engine)
    stages = ImportStages()
    Owner = Annotated[UUID, Depends(workspace_owner_dependency(local_auth))]
    router = APIRouter(prefix="/api/workspaces/{workspace_id}/markdown")

    def checked(action, *args):
        try:
            return action(*args)
        except KnowledgeItemNotFound as error:
            raise HTTPException(status_code=404, detail="找不到知识库资源。") from error
        except TransferError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    def authorize(owner_id: UUID, workspace_id: UUID):
        with Session(engine) as session:
            service._require_workspace(session, owner_id, workspace_id)

    async def bounded_body(request: Request, limit: int) -> bytes:
        length = request.headers.get("content-length")
        if length and length.isdecimal() and int(length) > limit:
            raise HTTPException(status_code=413, detail="导入请求超出大小限制。")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                raise HTTPException(status_code=413, detail="导入请求超出大小限制。")
            body.extend(chunk)
        return bytes(body)

    def stage_source(parser, body: bytes, owner_id: UUID, workspace_id: UUID):
        package = parser(body)
        size = sum(len((source.body or "").encode("utf-8")) + 512 for source in package.entries)
        source_id = stages.put(owner_id, workspace_id, package, size)
        return {"source_id": source_id, "files": [
            {"path": source.node.path, "markdown": source.body} for source in package.entries if source.body is not None
        ]}

    def stage_preview(raw: bytes, owner_id: UUID, workspace_id: UUID):
        try:
            data = PreviewRequest.model_validate_json(raw)
        except ValidationError as error:
            raise TransferError("转换结果或导入选项格式无效。") from error
        package = stages.get(data.source_id, owner_id, workspace_id, ImportPackage)
        prepared = prepare_import(service, owner_id, workspace_id, data, package)
        package_size = sum(len((source.body or "").encode("utf-8")) + 512 for source in package.entries)
        preview_id = stages.put(owner_id, workspace_id, prepared, len(raw) + package_size)
        return {
            "preview_id": preview_id,
            **prepared.plan.summary(),
        }

    @router.get("/export")
    def get_export(workspace_id: UUID, owner_id: Owner, page_id: UUID | None = None) -> dict[str, Any]:
        return checked(export_snapshot, service, owner_id, workspace_id, page_id)

    @router.post("/import/sources")
    async def upload_sources(workspace_id: UUID, owner_id: Owner, request: Request) -> dict[str, Any]:
        await run_in_threadpool(checked, authorize, owner_id, workspace_id)
        media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type == "application/zip":
            parser, limit = parse_zip, ZIP_LIMIT
        elif media_type == "application/json":
            parser, limit = parse_files, CONVERTED_LIMIT
        else:
            raise HTTPException(status_code=422, detail="请选择 Markdown 文件或 ZIP。")
        body = await bounded_body(request, limit)
        return await run_in_threadpool(checked, stage_source, parser, body, owner_id, workspace_id)

    @router.post("/import/preview")
    async def preview(workspace_id: UUID, owner_id: Owner, request: Request) -> dict[str, Any]:
        await run_in_threadpool(checked, authorize, owner_id, workspace_id)
        raw = await bounded_body(request, CONVERTED_LIMIT)
        return await run_in_threadpool(checked, stage_preview, raw, owner_id, workspace_id)

    @router.post("/import/apply")
    def apply(workspace_id: UUID, owner_id: Owner, data: ApplyRequest) -> dict[str, Any]:
        checked(authorize, owner_id, workspace_id)
        prepared = checked(stages.get, data.preview_id, owner_id, workspace_id, PreparedImport)
        result = checked(apply_import, service, owner_id, workspace_id, prepared)
        # A concurrent cancellation is harmless after the database transaction completes.
        try:
            stages.remove(data.preview_id, owner_id, workspace_id)
        except TransferError:
            pass
        return result

    @router.delete("/import/staged/{stage_id}", status_code=204)
    def discard(workspace_id: UUID, owner_id: Owner, stage_id: UUID) -> Response:
        checked(authorize, owner_id, workspace_id)
        checked(stages.remove, stage_id, owner_id, workspace_id)
        return Response(status_code=204)

    return router
