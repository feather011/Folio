from uuid import uuid4

import pytest

from folio.agent_runtime.source_ledger import SourceLedger
from folio.evidence_domain import EvidenceSpan


def test_undelivered_web_body_cannot_become_external_evidence():
    from datetime import UTC, datetime
    ledger = SourceLedger()
    source = ledger.register_external(provider='test', requested_url='https://example.org/',
                                      final_url='https://example.org/', title='Example',
                                      content_fingerprint='a' * 64, fetched_at=datetime.now(UTC))
    ledger.mark_body_not_delivered(source)
    with pytest.raises(ValueError, match='verified external'):
        ledger.external_candidate(source, ())


def test_evidence_uses_only_registered_exact_source_identity_and_locator():
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    span = EvidenceSpan(block_id="b", block_path=(0,), text_path=("content", 0, "text"),
                        start_cp=1, end_cp=3, fragment_hash="a" * 64)
    source_id = ledger.register_formal(origin="tool", page_id=page, revision_id=revision,
                                       granularity="fragment", spans=(span,))
    result = ledger.evidence_candidate(source_id, retention_basis="cited")
    assert (result.page_id, result.revision_id, result.spans) == (page, revision, (span,))
    with pytest.raises(ValueError):
        ledger.evidence_candidate(uuid4(), retention_basis="cited")


def test_transient_sensitive_and_unknown_sources_cannot_be_retained():
    ledger = SourceLedger()
    formal = ledger.register_formal(origin="focus", page_id=uuid4(), revision_id=uuid4(), granularity="page")
    ledger.require_retainable_derivation((formal,))
    for source_class in ("transient", "sensitive", "unknown"):
        source_id = ledger.register_nonretainable(source_class=source_class, origin="tool")
        with pytest.raises(ValueError):
            ledger.evidence_candidate(source_id, retention_basis="cited")
        with pytest.raises(ValueError):
            ledger.require_retainable_derivation((formal, source_id))
        with pytest.raises(ValueError):
            ledger.require_retainable_derivation((formal,))
    with pytest.raises(ValueError):
        ledger.require_retainable_derivation(())
    with pytest.raises(ValueError):
        ledger.require_retainable_derivation((uuid4(),))


def test_metadata_only_source_is_not_a_body_evidence_candidate():
    ledger = SourceLedger()
    identity = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(),
                                      granularity="page", evidence_eligible=False)
    ledger.require_retainable_derivation((identity,))
    with pytest.raises(ValueError):
        ledger.evidence_candidate(identity, retention_basis="cited")

    inconsistent = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(),
                                          granularity="page", metadata_only=True)
    assert not ledger.entry(inconsistent).evidence_eligible
    assert ledger.citable_formal_source(inconsistent) is None
    with pytest.raises(ValueError):
        ledger.evidence_candidate(inconsistent, retention_basis="cited")


def test_metadata_only_page_identity_never_becomes_read_evidence():
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    browsed = ledger.register_formal(origin="tool", page_id=page, revision_id=revision,
                                     granularity="page", evidence_eligible=False)
    read = ledger.register_formal(origin="tool", page_id=page, revision_id=revision,
                                  granularity="page", evidence_eligible=True)
    other_revision = ledger.register_formal(origin="tool", page_id=page, revision_id=uuid4(),
                                             granularity="page", evidence_eligible=True)

    assert ledger.citable_formal_source(browsed) is None
    assert ledger.citable_formal_source(read) == read
    assert ledger.citable_formal_source(other_revision) == other_revision

    ambiguous = ledger.register_formal(origin="tool", page_id=page, revision_id=revision,
                                       granularity="page", evidence_eligible=True)
    assert ledger.citable_formal_source(browsed) is None
    assert ledger.citable_formal_source(ambiguous) == ambiguous


def test_metadata_only_web_search_lead_can_guide_read_without_becoming_durable_evidence():
    ledger = SourceLedger()
    formal = ledger.register_formal(origin="tool", page_id=uuid4(), revision_id=uuid4(), granularity="page")
    lead = ledger.register_nonretainable(source_class="external_lead", origin="tool")
    ledger.require_retainable_derivation((formal,))
    with pytest.raises(ValueError, match="non-retainable"):
        ledger.require_retainable_derivation((formal, lead))


def test_read_web_body_is_registered_as_nonretainable_until_external_evidence_exists():
    ledger = SourceLedger()
    body_marker = "RSA02_FULL_PAGE_BODY_MARKER_7d4f6e"
    source_id = ledger.register_nonretainable(source_class="sensitive", origin="tool")
    entry = ledger.entry(source_id)
    assert entry.source_class == "sensitive"
    assert entry.retainable is False
    assert body_marker not in repr(entry)
    with pytest.raises(ValueError, match="not eligible"):
        ledger.evidence_candidate(source_id, retention_basis="cited")


def test_sensitive_web_tool_history_package_is_omitted_as_a_whole():
    from folio.session_domain import HistoryBundleCandidate, prepare_history_bundle

    body_marker = "RSA02_FULL_PAGE_BODY_MARKER_7d4f6e"
    candidate = HistoryBundleCandidate(
        payload=(f'{{"tool_result":"{body_marker}"}}').encode("utf-8"),
        message_count=1,
        protocol_complete=True,
        classifications=("sensitive",),
    )
    persisted = prepare_history_bundle(candidate)
    assert persisted.retention_state == "omitted"
    assert persisted.payload is None and persisted.digest is None
    assert body_marker not in repr(persisted.model_dump())


def test_run_source_aliases_are_stable_and_never_grant_evidence():
    first, second = SourceLedger(), SourceLedger()
    source = first.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(),
                                   granularity='page', evidence_eligible=False)
    alias = first.alias_for(source)
    assert first.alias_for(source) == alias
    assert first.resolve_reference(alias) == source
    with pytest.raises(ValueError):
        second.resolve_reference(alias)
    with pytest.raises(ValueError):
        first.resolve_reference('snotregistered')
    with pytest.raises(ValueError):
        first.evidence_candidate(first.resolve_reference(alias), retention_basis='cited')


def test_full_focus_model_input_uses_run_alias():
    from types import SimpleNamespace
    from folio.agent_runtime.runtime_service import AgentRuntimeService
    ledger = SourceLedger()
    page_id, revision_id = uuid4(), uuid4()
    source = ledger.register_formal(origin='focus', page_id=page_id, revision_id=revision_id, granularity='page')
    page = SimpleNamespace(page_id=page_id, revision_id=revision_id, title_snapshot='资料', blocks=[])
    rendered = AgentRuntimeService._instructions('', '', [page], {page_id: source}, ledger)
    assert ledger.alias_for(source) in rendered
    assert str(source) not in rendered


def test_research_tool_source_aliases_are_stable_and_preserve_page_identity():
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import _model_source_aliases
    ledger = SourceLedger()
    page, revision = uuid4(), uuid4()
    source = ledger.register_formal(origin='tool', page_id=page, revision_id=revision, granularity='page')
    result = {'candidates':[{'source_id':str(source), 'page_id':str(page), 'body':'untrusted text'}]}
    research = SimpleNamespace(mode_id='research', ledger=ledger)
    first = _model_source_aliases(research, result)
    second = _model_source_aliases(research, result)
    assert first == second and first is not result
    alias = first['candidates'][0]['source_id']
    assert ledger.resolve_reference(alias) == source
    assert first['candidates'][0]['page_id'] == str(page)
    assert result['candidates'][0]['source_id'] == str(source)
    editing = SimpleNamespace(mode_id='editing', ledger=ledger)
    assert _model_source_aliases(editing, result)['candidates'][0]['source_id'] == alias


def test_research_alias_does_not_rewrite_untrusted_document_properties():
    from types import SimpleNamespace
    from folio.agent_runtime.research_tools import _model_source_aliases
    ledger = SourceLedger()
    source = ledger.register_formal(origin='tool', page_id=uuid4(), revision_id=uuid4(), granularity='page')
    embedded = str(uuid4())
    result = {'source_id':str(source), 'blocks':[{'props':{'source_id':embedded}}]}
    rendered = _model_source_aliases(SimpleNamespace(mode_id='research', ledger=ledger), result)
    assert rendered['blocks'][0]['props']['source_id'] == embedded
    assert ledger.resolve_reference(rendered['source_id']) == source
