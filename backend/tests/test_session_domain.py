from pathlib import Path
import ast
from uuid import uuid4

import pytest

from folio.session_domain import (
    BusinessMessageCandidate,
    FrozenSource,
    HistoryBundleCandidate,
    PersistedBusinessMessage,
    PersistedHistoryBundle,
    SessionRunBasis,
    SuccessfulTurnCommit,
    RetrievalRevisionSetMismatch,
    SourceRevisionConflict,
    commit_digest,
    merge_effective_sources,
    prepare_history_bundle,
    prepare_message,
    validate_retrieval_candidate_versions,
)


def _external_document_artifact(source_id):
    from datetime import UTC, datetime
    from hashlib import sha256
    from folio.document_citation_domain import DocumentCitation, DocumentCitationSource
    from folio.editing_draft_domain import EditingPageDraftCandidate
    from folio.evidence_domain import ExternalEvidenceCandidate, ExternalExcerptCandidate

    citation_id = uuid4()
    quote = "原文中的技术结论。"
    citation = DocumentCitation(citation_id=citation_id, sources=(DocumentCitationSource(
        source_id=source_id, source_kind="external", provider="tavily",
        source_url="https://example.org/source", title="Source", excerpt=quote,
    ),))
    draft = EditingPageDraftCandidate(
        title="Generated document", blocks=({
            "id": "paragraph", "type": "paragraph", "props": {},
            "content": [{"type": "folioCitation", "props": {
                "documentCitationId": str(citation_id), "displayLabel": "[1]",
            }}], "children": [],
        },), external_source_ids=(source_id,), document_citations=(citation,),
    )
    external = ExternalEvidenceCandidate(
        source_id=source_id, provider="tavily", requested_url="https://example.org/source",
        final_url="https://example.org/source", title="Source", content_fingerprint="a" * 64,
        fetched_at=datetime.now(UTC), excerpts=(ExternalExcerptCandidate(
            quote=quote, start_cp=0, end_cp=len(quote),
            excerpt_hash=sha256(quote.encode("utf-8")).hexdigest(),
        ),),
    )
    return draft, external


def test_document_citation_can_retain_external_source_without_chat_citation():
    from folio.evidence_domain import ExternalEvidenceCandidate

    source_id = uuid4()
    draft, external = _external_document_artifact(source_id)
    basis = SessionRunBasis(
        context_snapshot_id=uuid4(), context_snapshot_fingerprint="a" * 64,
        context_config_version=1, session_config_version=1, session_override_version=1,
        mode="editing", capability_ids=("web_read",), search_policy={},
    )
    commit = SuccessfulTurnCommit(
        run_id=uuid4(), expected_history_version=0, basis=basis,
        user_message=PersistedBusinessMessage(role="user", content="Create a sourced document",
                                              retention_state="retained", retention_class="safe"),
        assistant_message=PersistedBusinessMessage(role="assistant", content="Draft ready",
                                                   retention_state="retained", retention_class="safe"),
        model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0,
                                             omission_reason="policy"),
        external_evidence=(external,), new_page_draft=draft,
    )
    assert commit.external_evidence[0].source_id == source_id


def test_external_evidence_not_cited_by_turn_or_document_is_rejected():
    from datetime import UTC, datetime
    from hashlib import sha256
    from folio.evidence_domain import ExternalEvidenceCandidate, ExternalExcerptCandidate

    quote = "Evidence"
    external = ExternalEvidenceCandidate(
        source_id=uuid4(), provider="tavily", requested_url="https://example.org/source",
        final_url="https://example.org/source", title="Source", content_fingerprint="a" * 64,
        fetched_at=datetime.now(UTC), excerpts=(ExternalExcerptCandidate(
            quote=quote, start_cp=0, end_cp=len(quote), excerpt_hash=sha256(quote.encode()).hexdigest(),
        ),),
    )
    basis = SessionRunBasis(
        context_snapshot_id=uuid4(), context_snapshot_fingerprint="a" * 64,
        context_config_version=1, session_config_version=1, session_override_version=1,
        mode="research", capability_ids=("web_read",), search_policy={},
    )
    with pytest.raises(ValueError, match="Only sources cited"):
        SuccessfulTurnCommit(
            run_id=uuid4(), expected_history_version=0, basis=basis,
            user_message=PersistedBusinessMessage(role="user", content="question",
                                                  retention_state="retained", retention_class="safe"),
            assistant_message=PersistedBusinessMessage(role="assistant", content="answer",
                                                       retention_state="retained", retention_class="safe"),
            model_history=PersistedHistoryBundle(retention_state="omitted", message_count=0,
                                                 omission_reason="policy"),
            external_evidence=(external,),
        )


def source(revision: int, *, selector_id=None, origin="context", page_id=None):
    return FrozenSource(
        page_id=page_id or PAGE,
        revision_id=REVISION_IDS[revision],
        revision_number=revision,
        title_snapshot=f"Page r{revision}",
        selector_ids=(selector_id,) if selector_id else (),
        origin=origin,
        injection_mode="full" if origin == "session_focus" else None,
    )


PAGE = uuid4()
REVISION_IDS = {1: uuid4(), 2: uuid4()}


def test_session_domain_does_not_import_framework_or_database_types():
    source_path = Path(__file__).resolve().parents[1] / "folio" / "session_domain.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert not any(name.startswith(("sqlalchemy", "pydantic_ai")) for name in imports)


def test_run_basis_rejects_duplicate_effective_page_identity():
    frozen = source(1)
    with pytest.raises(ValueError, match="only one Revision"):
        SessionRunBasis(
            context_snapshot_id=uuid4(),
            context_snapshot_fingerprint="a" * 64,
            context_config_version=1,
            session_config_version=1,
            session_override_version=1,
            mode="research",
            capability_ids=("read_page",),
            search_policy={},
            effective_sources=(frozen, frozen),
        )


def test_session_addition_revision_overrides_context_and_exclusion_wins():
    excluded = uuid4()
    context = (source(1), source(1, page_id=excluded))
    selector = uuid4()
    session = (source(2, selector_id=selector, origin="session_focus"),)

    result = merge_effective_sources(context, session, excluded_page_ids={excluded})

    assert [(item.page_id, item.revision_number) for item in result] == [(PAGE, 2)]
    assert result[0].origin == "session_focus"


def test_equal_selector_overlap_deduplicates_but_revision_disagreement_rejects():
    first, second = uuid4(), uuid4()
    same = merge_effective_sources(
        (),
        (source(2, selector_id=first, origin="session_focus"),
         source(2, selector_id=second, origin="session_scope")),
    )
    assert len(same) == 1

    with pytest.raises(SourceRevisionConflict) as error:
        merge_effective_sources(
            (),
            (source(1, selector_id=first, origin="session_focus"),
             source(2, selector_id=second, origin="session_scope")),
        )
    assert error.value.page_id == PAGE
    assert set(error.value.selector_ids) == {first, second}


def test_retrieval_candidate_version_mismatch_rejects_entire_candidate_set():
    other_page = uuid4()
    valid_candidates = ((PAGE, REVISION_IDS[1]),)
    validate_retrieval_candidate_versions({PAGE: REVISION_IDS[1]}, valid_candidates)
    with pytest.raises(RetrievalRevisionSetMismatch):
        validate_retrieval_candidate_versions(
            {PAGE: REVISION_IDS[1], other_page: REVISION_IDS[1]},
            ((PAGE, REVISION_IDS[1]), (other_page, REVISION_IDS[2])),
        )


def test_successful_turn_cannot_claim_sources_outside_its_frozen_basis():
    basis = SessionRunBasis(
        context_snapshot_id=uuid4(), context_snapshot_fingerprint="a" * 64,
        context_config_version=1, session_config_version=1, session_override_version=1,
        mode="research", capability_ids=(), search_policy={},
    )
    with pytest.raises(ValueError, match="frozen Run source map"):
        SuccessfulTurnCommit(
            run_id=uuid4(), expected_history_version=0, basis=basis,
            user_message=PersistedBusinessMessage(
                role="user", content="question", retention_state="retained", retention_class="safe",
            ),
            assistant_message=PersistedBusinessMessage(
                role="assistant", content="citation", retention_state="source_bound",
                retention_class="source_bound", source_refs=((uuid4(), uuid4()),),
            ),
            model_history=PersistedHistoryBundle(
                retention_state="omitted", message_count=0, omission_reason="policy",
            ),
        )


@pytest.mark.parametrize("classification", ["transient", "sensitive", "unknown", "formal_source_body"])
def test_nonpersistable_business_content_is_omitted(classification):
    decision = prepare_message(BusinessMessageCandidate(
        role="assistant", content="private body", retention_class=classification,
    ))
    assert decision.content is None
    assert decision.retention_state == "omitted"
    assert decision.replay_eligible is False


def test_unknown_derivative_is_omitted_and_safe_source_bound_text_keeps_references():
    uncertain = prepare_message(BusinessMessageCandidate(
        role="assistant", content="possibly derived", retention_class="safe",
        derived_from_transient=True,
    ))
    assert uncertain.retention_state == "omitted"

    page_id, revision_id = uuid4(), uuid4()
    sourced = prepare_message(BusinessMessageCandidate(
        role="assistant", content="The note says ...", retention_class="source_bound",
        source_refs=((page_id, revision_id),),
    ))
    assert sourced.content == "The note says ..."
    assert sourced.retention_state == "source_bound"
    assert sourced.source_refs == ((page_id, revision_id),)
    assert sourced.replay_eligible is False


def test_source_bound_message_without_provenance_is_omitted():
    decision = prepare_message(BusinessMessageCandidate(
        role="assistant", content="derived from note", retention_class="source_bound",
    ))
    assert decision.content is None
    assert decision.retention_state == "omitted"


def test_native_history_is_all_or_nothing_and_never_partially_keeps_protocol():
    safe = prepare_history_bundle(HistoryBundleCandidate(
        payload=b'{"messages":["safe"]}', message_count=1, protocol_complete=True,
        classifications=("safe",),
    ))
    assert safe.retention_state == "complete"
    assert safe.payload is not None

    unsafe = prepare_history_bundle(HistoryBundleCandidate(
        payload=b'{"messages":["safe","temporary"]}', message_count=2, protocol_complete=True,
        classifications=("safe", "transient"),
    ))
    assert unsafe.retention_state == "omitted"
    assert unsafe.payload is None
    assert unsafe.digest is None

    source_bound = prepare_history_bundle(HistoryBundleCandidate(
        payload=b'{"messages":["contains raw tool result"]}', message_count=1, protocol_complete=True,
        classifications=("source_bound",),
    ))
    assert source_bound.retention_state == "omitted"
    assert source_bound.payload is None


def test_idempotency_digest_uses_only_persisted_envelope():
    message_a = prepare_message(BusinessMessageCandidate(
        role="user", content="ordinary prompt", retention_class="safe",
    ))
    message_b = prepare_message(BusinessMessageCandidate(
        role="user", content="temporary text A", retention_class="transient",
    ))
    message_c = prepare_message(BusinessMessageCandidate(
        role="user", content="temporary text B", retention_class="transient",
    ))

    base = {"session_id": str(uuid4()), "run_id": str(uuid4()), "history_version": 0}
    # Non-persistable source bytes are absent from the canonical commit envelope.
    assert message_b.content is None and message_c.content is None
    digest_b = commit_digest({**base, "messages": [message_a.model_dump(mode="json"), message_b.model_dump(mode="json")]})
    digest_c = commit_digest({**base, "messages": [message_a.model_dump(mode="json"), message_c.model_dump(mode="json")]})
    assert digest_b == digest_c
