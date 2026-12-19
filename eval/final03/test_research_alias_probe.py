from uuid import uuid4
import pytest
from folio.agent_runtime.source_ledger import SourceLedger
from research_alias_probe import ResearchSourceAliases


def test_alias_round_trip_requires_actual_run_source():
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                    granularity='page', evidence_eligible=False)
    aliases = ResearchSourceAliases(ledger)
    label = aliases.issue(source)
    assert label == aliases.issue(source)
    assert aliases.resolve(label) == source
    with pytest.raises(ValueError):
        aliases.issue(uuid4())
    with pytest.raises(ValueError):
        aliases.resolve('S99999')


def test_alias_from_another_run_is_never_accepted():
    one, two = SourceLedger(), SourceLedger()
    source = one.register_nonretainable(source_class='transient', origin='user_input')
    label = ResearchSourceAliases(one).issue(source)
    with pytest.raises(ValueError):
        ResearchSourceAliases(two).resolve(label)


def test_alias_does_not_turn_metadata_into_evidence():
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                    granularity='page', evidence_eligible=False)
    aliases = ResearchSourceAliases(ledger)
    with pytest.raises(ValueError):
        ledger.evidence_candidate(aliases.resolve(aliases.issue(source)), retention_basis='cited')
