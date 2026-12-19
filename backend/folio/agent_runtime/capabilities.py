from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from pydantic_ai.capabilities import AgentCapability


CapabilityFactory = Callable[[], AgentCapability[Any]]


class CapabilityAllowlist:
    """Resolves server-approved capability IDs; never imports client-supplied names."""

    def __init__(self, approved: dict[str, CapabilityFactory] | None = None):
        self._approved = dict(approved or {})

    def resolve(self, capability_ids: Iterable[str]) -> tuple[AgentCapability[Any], ...]:
        resolved: list[AgentCapability[Any]] = []
        for capability_id in capability_ids:
            factory = self._approved.get(capability_id)
            if factory is None:
                raise ValueError("请求包含未批准的 Agent capability。")
            resolved.append(factory())
        return tuple(resolved)
