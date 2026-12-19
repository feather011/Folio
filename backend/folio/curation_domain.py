"""Framework-independent contracts for a user-reviewed Curator plan."""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .curator_domain import CuratorSourceRef


class CurationActionRequest(BaseModel):
    """Small model-facing request; server derives the stored operation and basis."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action_type: Literal["set_tag", "add_tag", "remove_tag", "move_node", "rename_node"] = Field(
        description="标签操作优先使用 add_tag 或 remove_tag；set_tag 必须同时提供 present。")
    target_id: UUID = Field(description="要整理的目标节点 UUID，区别于正文证据的短别名。")
    source_ids: tuple[UUID | str, ...] = Field(min_length=1, max_length=8,
        description="逐项选择支持操作的正文 source_id 短别名。页面目标须包含该页正文来源，不能填页面 UUID 或巡检身份。")
    value: str | None = Field(default=None, max_length=160,
        description="标签名、目标文件夹 ID 或唯一名称、或新标题。移动到工作区根目录时才使用 null。")
    present: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_explicit_tag_action(cls, value):
        if isinstance(value, dict) and value.get("action_type") in {"add_tag", "remove_tag"}:
            present = value["action_type"] == "add_tag"
            if value.get("present") is not None and value["present"] is not present:
                raise ValueError("Explicit tag action conflicts with present.")
            return {**value, "action_type": "set_tag", "present": present}
        return value

    @field_validator("source_ids", mode="before")
    @classmethod
    def normalize_sources(cls, value):
        # 仅展开单一 item 形状，运行内别名由工具边界解析并校验。
        if isinstance(value, dict) and set(value) == {"item"}:
            value = value["item"]
        value = (value,) if isinstance(value, str) else value
        if isinstance(value, (list, tuple)):
            def normalize_reference(item):
                if isinstance(item, str):
                    try:
                        return UUID(item)
                    except ValueError:
                        return item
                return item
            return tuple(normalize_reference(item) for item in value)
        return value

    @model_validator(mode="after")
    def validate_action_shape(self):
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("Action source IDs must be unique.")
        if self.action_type == "set_tag" and (not self.value or self.present is None):
            raise ValueError("Tag actions need a tag name and add/remove choice.")
        if self.action_type == "move_node" and self.present is not None:
            raise ValueError("Move actions do not accept a tag choice.")
        if self.action_type == "rename_node" and (not self.value or self.present is not None):
            raise ValueError("Rename actions need a title and do not accept a tag choice.")
        return self


class CurationActionCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action_id: UUID
    action_type: Literal["set_tag", "move_node", "rename_node"]
    target_id: UUID
    operation: dict[str, Any]
    target_basis: dict[str, Any]
    sources: tuple[CuratorSourceRef, ...] = Field(min_length=1, max_length=8)

    def durable_descriptor(self) -> dict[str, Any]:
        return {
            "action_type": self.action_type,
            "target_id": str(self.target_id),
            "operation": self.operation,
            "target_basis": self.target_basis,
            "sources": sorted((str(item.page_id), str(item.revision_id), item.revision_number)
                              for item in self.sources),
        }


class CurationPlanCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    plan_id: UUID
    summary: str = Field(min_length=1, max_length=1000)
    scope_basis: tuple[CuratorSourceRef, ...] = Field(max_length=100_000)
    actions: tuple[CurationActionCandidate, ...] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_candidates(self):
        if len({item.action_id for item in self.actions}) != len(self.actions):
            raise ValueError("Curation action IDs must be unique.")
        if len({(item.page_id, item.revision_id) for item in self.scope_basis}) != len(self.scope_basis):
            raise ValueError("Curation scope identities must be unique.")
        scope = {(item.page_id, item.revision_id) for item in self.scope_basis}
        for action in self.actions:
            if not {(item.page_id, item.revision_id) for item in action.sources} <= scope:
                raise ValueError("Curation action sources must belong to the frozen Run scope.")
        return self

    @property
    def basis_fingerprint(self) -> str:
        payload = sorted((str(item.page_id), str(item.revision_id), item.revision_number)
                         for item in self.scope_basis)
        return sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()

    @property
    def candidate_fingerprint(self) -> str:
        payload = json.dumps(self.durable_descriptor(), sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False)
        return sha256(payload.encode("utf-8")).hexdigest()

    def durable_descriptor(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "scope_basis": sorted((str(item.page_id), str(item.revision_id), item.revision_number)
                                  for item in self.scope_basis),
            "actions": sorted((item.durable_descriptor() for item in self.actions),
                              key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False)),
        }


class CurationActionView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    action_type: str
    target_id: UUID | None
    operation: dict[str, Any] | None
    status: str
    result_code: str | None
    current_target_title: str | None = None
    destination_title: str | None = None


class CurationPlanView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    summary: str
    status: str
    expires_at: str
    actions: tuple[CurationActionView, ...]
