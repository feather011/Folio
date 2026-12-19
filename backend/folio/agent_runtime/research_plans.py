"""Bounded process-local plan previews; no prompt or plan is written to the database."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import re
from threading import RLock
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PlanUnavailable(Exception):
    pass


class ResearchDimension(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,40}$')
    objective: str = Field(min_length=1, max_length=300)
    required: bool = True


class ResearchPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    goal: str = Field(min_length=1, max_length=1000)
    dimensions: tuple[ResearchDimension, ...] = Field(min_length=1, max_length=8)
    deliverable: str = Field(default='简洁的研究简报', min_length=1, max_length=300)

    @model_validator(mode='after')
    def unique_dimensions(self):
        if len({d.id for d in self.dimensions}) != len(self.dimensions):
            raise ValueError('Duplicate dimension ID.')
        return self


class PlanningDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['direct', 'plan']
    plan: ResearchPlan


def classify_intent(prompt: str) -> str:
    """Only obvious intent/shape is classified here; ambiguity is left to one model call."""
    if re.search(r'先.{0,8}(计划|规划)|展示计划|给[我出].{0,3}计划|\b(plan first|show.*plan)\b', prompt, re.I):
        return 'plan'
    if re.search(r'直接(回答|执行|开始)|跳过计划|不用.{0,3}计划|\b(answer directly|skip.*plan)\b', prompt, re.I):
        return 'direct'
    if re.search(r'比较|对比|综合|多维|简报|研究报告|\b(compare|research brief|trade-offs)\b', prompt, re.I):
        return 'plan'
    if re.search(r'^(什么是|何为|哪里|谁|何时|what is\b|where\b|who\b|when\b)', prompt.strip(), re.I):
        return 'direct'
    return 'classify'


def explicitly_requests_public_sources(prompt: str) -> bool:
    """Recognize explicit public-source requirements without classifying ordinary edits as research."""
    return bool(re.search(
        r'公开(?:网页|网站|来源|资料|内容|信息)|网页(?:来源|资料)|联网(?:搜索|资料|研究)|'
        r'外部(?:网页|来源|资料)|网上(?:资料|来源)|权威(?:网页|网站|来源|资料)|'
        r'官方(?:文档|教程|网站|资料|网页)|'
        r'官方[\u4e00-\u9fffA-Za-z0-9_-]{1,12}(?:文档|教程|网站|资料|网页|来源|内容)|官网|'
        r'\b(?:public\s+(?:web|website|sources?)|web\s+sources?|online\s+sources?)\b',
        prompt, re.I,
    ))


def explicitly_requests_internal_sources(prompt: str) -> bool:
    """Recognize when the user explicitly asks to ground work in Folio material."""
    return bool(re.search(
        r'内部(?:知识库|笔记|资料|文档|材料|知识)|'
        r'(?:团队)?内部[\s\S]{0,32}?(?:笔记|资料|文档|约定|知识库)|'
        r'团队(?:内部资料|内部笔记|内部文档|笔记)|'
        r'Folio\s*(?:工作区|知识库)|工作区(?:笔记|资料|文档)|'
        r'\b(?:internal\s+(?:notes?|documents?|knowledge|sources?)|workspace\s+(?:notes?|knowledge))\b',
        prompt, re.I,
    ))


def basis_digest(basis, history_version: int) -> str:
    value = basis.model_dump(mode='json', exclude={'capability_ids'})
    value['history_version'] = history_version
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode()).hexdigest()


@dataclass
class PlanEntry:
    owner_id: UUID
    workspace_id: UUID
    session_id: UUID
    request: str
    basis: str
    plan: ResearchPlan
    intent: Literal['direct', 'plan']
    expires_at: datetime
    version: int = 1
    run_id: UUID | None = None
    admission: object | None = None
    submission_id: UUID | None = None
    action_digest: str | None = None


class PlanStore:
    def __init__(self, *, clock=None, capacity=128):
        self.clock = clock or (lambda: datetime.now(UTC))
        self.capacity = capacity
        self.lock = RLock()
        self.entries: dict[UUID, PlanEntry] = {}

    def put(self, owner, workspace, session, request, basis, plan, *, intent) -> UUID:
        with self.lock:
            self.entries = {key: value for key, value in self.entries.items()
                            if value.expires_at > self.clock()}
            if len(self.entries) >= self.capacity:
                raise PlanUnavailable('计划准备容量已满，请稍后重试。')
            handle = uuid4()
            self.entries[handle] = PlanEntry(owner, workspace, session, request, basis, plan, intent,
                                             self.clock() + timedelta(minutes=10))
            return handle

    def get(self, handle, owner, workspace, session, request) -> PlanEntry:
        with self.lock:
            entry = self.entries.get(handle)
            if (entry is None or (entry.owner_id, entry.workspace_id, entry.session_id, entry.request)
                    != (owner, workspace, session, request) or self.clock() >= entry.expires_at):
                raise PlanUnavailable('计划已失效或不可用，请重新准备。')
            return entry
