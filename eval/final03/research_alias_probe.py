"""Isolated feasibility probe; no production integration or authorization change."""
from secrets import token_hex
from uuid import UUID


class ResearchSourceAliases:
    """Map model-selected aliases only to identities registered in this run's ledger."""

    def __init__(self, ledger):
        self._ledger = ledger
        self._forward = {}
        self._reverse = {}

    def issue(self, source_id: UUID) -> str:
        self._ledger.entry(source_id)
        if source_id not in self._forward:
            alias = 's' + token_hex(6)
            while alias in self._reverse:
                alias = 's' + token_hex(6)
            self._forward[source_id] = alias
            self._reverse[alias] = source_id
        return self._forward[source_id]

    def resolve(self, alias: str) -> UUID:
        source_id = self._reverse.get(alias)
        if source_id is None:
            raise ValueError('Unknown run source alias.')
        self._ledger.entry(source_id)
        return source_id
