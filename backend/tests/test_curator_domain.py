from uuid import uuid4

import pytest
from pydantic import ValidationError

from folio.curator_domain import CuratorCoverage, CuratorFinding, CuratorSourceRef, InspectionReport


def source_ref():
    return CuratorSourceRef(page_id=uuid4(), revision_id=uuid4(), revision_number=1)


def test_complete_coverage_requires_every_scoped_page_to_be_inspected():
    with pytest.raises(ValidationError):
        CuratorCoverage(
            scope_page_count=8,
            inspected_page_count=7,
            unavailable_page_count=0,
            status="complete",
            stop_reason="none",
        )

    coverage = CuratorCoverage(
        scope_page_count=8,
        inspected_page_count=6,
        unavailable_page_count=1,
        status="partial",
        stop_reason="time_budget",
    )
    assert coverage.covered_page_count == 7


def test_deterministic_finding_requires_a_rule_and_stable_page_revision_source():
    source = source_ref()
    with pytest.raises(ValidationError):
        CuratorFinding(
            finding_id=uuid4(),
            kind="untagged_page",
            basis="deterministic",
            summary="Page has no tags",
            sources=(source,),
        )

    finding = CuratorFinding(
        finding_id=uuid4(),
        kind="untagged_page",
        basis="deterministic",
        rule_id="untagged_page_v1",
        summary="Page has no tags",
        sources=(source,),
    )
    assert finding.sources[0].revision_id == source.revision_id


def test_semantic_finding_cannot_reference_duplicate_sources_or_store_body_text():
    source = source_ref()
    with pytest.raises(ValidationError):
        CuratorFinding(
            finding_id=uuid4(),
            kind="topic_cluster",
            basis="model_inference",
            summary="These pages may concern the same topic.",
            sources=(source, source),
        )

    with pytest.raises(ValidationError):
        CuratorFinding(
            finding_id=uuid4(),
            kind="topic_cluster",
            basis="model_inference",
            summary="These pages may concern the same topic.",
            sources=(source,),
            source_body="copied page text",
        )


def test_inspection_report_rejects_findings_outside_the_inspected_scope():
    in_scope = source_ref()
    outside_scope = source_ref()
    with pytest.raises(ValidationError):
        InspectionReport(
            coverage=CuratorCoverage(
                scope_page_count=1,
                inspected_page_count=1,
                unavailable_page_count=0,
                status="complete",
                stop_reason="none",
            ),
            scoped_page_ids=(in_scope.page_id,),
            findings=(CuratorFinding(
                finding_id=uuid4(),
                kind="untagged_page",
                basis="deterministic",
                rule_id="untagged_page_v1",
                summary="Page has no tags",
                sources=(outside_scope,),
            ),),
        )
