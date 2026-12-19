"""Reassess complete persisted history groups against a frozen Run's current access."""

from dataclasses import dataclass, field
from hashlib import sha256
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select

from .agent_runtime.contracts import ActorIdentity
from .agent_runtime.source_ledger import SourceLedger
from .source_access import SourceUnavailable, read_exact_revisions_in_uow
from .run_service import RunAdmissionService
from .session_model_history import SERIALIZER_VERSION, deserialize_history
from .evidence_models import CitationRow, CitationEvidenceRow, ExternalEvidenceRow, EvidenceRecordRow
from .session_models import SessionMessageRow, SessionMessageSourceRow, SessionModelHistoryRow, SessionTurnRow


@dataclass(frozen=True)
class HistoryGroup:
    turn_id: UUID
    turn_sequence: int
    messages: tuple[object, ...] = field(repr=False)
    sources: tuple[tuple[UUID, UUID], ...] = ()


def authorized_history(runs: RunAdmissionService, actor: ActorIdentity, context_id: UUID, session_id: UUID,
                       run_id: UUID, *, fence: int, include_pointer=False) -> tuple[HistoryGroup, ...]:
    """Return only complete, protocol-valid groups with authorized frozen sources."""
    with runs.sessions._uow(actor.owner_id, actor.workspace_id, context_id,
                             session_id=session_id, write=True) as db:
        row = runs.require_fence_in_uow(db, run_id, session_id=session_id, fence=fence,
                                        allowed_states=frozenset({"preparing", "running"}))
        frozen = {item["page_id"]: item["revision_id"] for item in row.frozen_sources}
        focus = {item["page_id"] for item in row.search_policy.get("focus", [])}
        scopes = {item["mode_id"]: set(item["page_ids"]) for item in row.search_policy.get("scopes", [])}
        permitted = focus | scopes.get(row.selected_mode_id, set())
        groups = []
        turns = db.scalars(select(SessionTurnRow).where(SessionTurnRow.session_id == session_id)
                           .order_by(SessionTurnRow.turn_sequence.desc())).all()
        expected = row.expected_history_version
        seen_calls = set()
        for turn in turns:
            # Context 时代的迁移库没有网页来源表。工作区会话始终检查含删除标记的依赖。
            if turn.turn_sequence != expected or (context_id is None and db.scalar(
                    select(ExternalEvidenceRow.id).where(ExternalEvidenceRow.turn_id == turn.id))):
                break
            bundle = db.scalar(select(SessionModelHistoryRow).where(
                SessionModelHistoryRow.session_id == session_id, SessionModelHistoryRow.turn_id == turn.id,
            ))
            if bundle is None:
                break
            business = db.scalars(select(SessionMessageRow).where(
                SessionMessageRow.session_id == session_id, SessionMessageRow.turn_id == turn.id,
            )).all()
            if (len(business) != 2 or any(message.retention_state == "omitted"
                                          or message.retention_class not in {"safe", "source_bound"}
                                          for message in business)):
                break
            source_rows = db.execute(select(SessionMessageSourceRow.message_id, SessionMessageSourceRow.page_id,
                                            SessionMessageSourceRow.revision_id)
                                     .join(SessionMessageRow, SessionMessageRow.id == SessionMessageSourceRow.message_id)
                                     .where(SessionMessageRow.session_id == session_id,
                                            SessionMessageRow.turn_id == turn.id)).all()
            refs = tuple(sorted({(page, revision) for _, page, revision in source_rows},
                                key=lambda item: (str(item[0]), str(item[1]))))
            source_message_ids = {message_id for message_id, _, _ in source_rows}
            if (any(message.retention_state == "source_bound" and message.id not in source_message_ids
                    for message in business)
                    or len({page for page, _ in refs}) != len(refs)
                    or any(str(page) not in permitted or frozen.get(str(page)) != str(revision)
                           for page, revision in refs)):
                break
            try:
                read_exact_revisions_in_uow(db, actor, refs)
            except SourceUnavailable:
                break
            if bundle.retention_state != "complete" or bundle.payload is None:
                # 只接受紧邻轮的唯一、可见内部引用；省略的聊天和工具正文绝不恢复。
                if (include_pointer and not groups and len(refs)==1 and bundle.omission_reason=="policy"
                        and bundle.retention_state=="omitted"):
                    assistant = next((m for m in business if m.role=="assistant" and
                                      m.retention_state=="source_bound"),None)
                    if assistant:
                        cited = set(db.execute(select(EvidenceRecordRow.page_id,EvidenceRecordRow.revision_id)
                            .join(CitationEvidenceRow,CitationEvidenceRow.evidence_id==EvidenceRecordRow.id)
                            .join(CitationRow,CitationRow.id==CitationEvidenceRow.citation_id)
                            .where(CitationRow.message_id==assistant.id, CitationRow.turn_id==turn.id,
                                   EvidenceRecordRow.turn_id==turn.id,EvidenceRecordRow.session_id==session_id,
                                   EvidenceRecordRow.workspace_id==actor.workspace_id,
                                   EvidenceRecordRow.owner_id==actor.owner_id)))
                        if cited == set(refs):
                            groups.append(HistoryGroup(turn.id, turn.turn_sequence, (), refs))
                break
            raw = bundle.payload.encode("utf-8")
            if bundle.serializer_version != SERIALIZER_VERSION or bundle.payload_digest != sha256(raw).hexdigest():
                break
            decoded = deserialize_history(raw, serializer_version=bundle.serializer_version,
                                          framework_version=bundle.framework_version)
            if decoded.state != "available" or len(decoded.messages) != bundle.message_count:
                break
            calls = {p.tool_call_id for m in decoded.messages for p in m.parts if p.part_kind=="tool-call"}
            if calls & seen_calls:
                break
            seen_calls.update(calls)
            groups.append(HistoryGroup(turn.id, turn.turn_sequence, decoded.messages, refs))
            expected -= 1
        # Only selected groups become model-visible; ledger registration happens
        # later, after complete-Turn token-budget selection by the caller.
        return tuple(reversed(groups))


def register_selected_history(groups: tuple[HistoryGroup, ...], ledger: SourceLedger) -> None:
    for group in groups:
        for page_id, revision_id in group.sources:
            ledger.register_formal(origin="history", page_id=page_id, revision_id=revision_id,
                                   granularity="page", evidence_eligible=False, metadata_only=not group.messages)


def select_complete_history(groups: tuple[HistoryGroup, ...], *, available_tokens: int,
                            count_group: Callable[[HistoryGroup], int]) -> tuple[HistoryGroup, ...]:
    """Keep the newest contiguous complete Turns; never split a protocol bundle."""
    if available_tokens < 0:
        raise ValueError("History budget cannot be negative.")
    selected = []
    remaining = available_tokens
    for group in reversed(groups):
        cost = count_group(group)
        if type(cost) is not int or cost < 0:
            raise ValueError("History estimator is not reliable.")
        if cost > remaining:
            break
        selected.append(group)
        remaining -= cost
    return tuple(reversed(selected))
