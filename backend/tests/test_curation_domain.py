from uuid import uuid4

import pytest
from pydantic import ValidationError

from folio.curator_domain import CuratorSourceRef
from folio.curation_domain import CurationActionCandidate, CurationActionRequest, CurationPlanCandidate


def test_single_item_source_wrapper_keeps_uuid_and_uniqueness_constraints():
    source = uuid4()
    action = CurationActionRequest.model_validate({
        'action_type': 'set_tag', 'target_id': str(uuid4()),
        'source_ids': {'item': str(source)}, 'value': '主题', 'present': True,
    })
    assert action.source_ids == (source,)
    with pytest.raises(ValueError):
        CurationActionRequest.model_validate({'action_type': 'set_tag', 'target_id': str(uuid4()),
            'source_ids': {'item': [str(source), str(source)]}, 'value': '主题', 'present': True})
    with pytest.raises(ValueError):
        CurationActionRequest.model_validate({'action_type': 'set_tag', 'target_id': str(uuid4()),
            'source_ids': {'item': str(source), 'extra': 'ignored'}, 'value': '主题', 'present': True})


def test_explicit_tag_actions_resolve_direction_without_guessing():
    source, target = uuid4(), uuid4()
    add = CurationActionRequest.model_validate({'action_type': 'add_tag', 'target_id': str(target),
        'source_ids': [str(source)], 'value': '主题'})
    remove = CurationActionRequest.model_validate({'action_type': 'remove_tag', 'target_id': str(target),
        'source_ids': [str(source)], 'value': '主题'})
    assert (add.action_type, add.present) == ('set_tag', True)
    assert (remove.action_type, remove.present) == ('set_tag', False)
    with pytest.raises(ValueError):
        CurationActionRequest.model_validate({'action_type': 'add_tag', 'target_id': str(target),
            'source_ids': [str(source)], 'value': '主题', 'present': False})
    with pytest.raises(ValueError):
        CurationActionRequest.model_validate({'action_type': 'set_tag', 'target_id': str(target),
            'source_ids': [str(source)], 'value': '主题'})


def test_model_action_requests_are_small_but_operation_specific():
    assert CurationActionRequest(action_type="set_tag", target_id=uuid4(), source_ids=(uuid4(),),
                                 value="retrieval", present=True)
    with pytest.raises(ValidationError):
        CurationActionRequest(action_type="set_tag", target_id=uuid4(), source_ids=(uuid4(),),
                              value="retrieval")
    with pytest.raises(ValidationError):
        CurationActionRequest(action_type="rename_node", target_id=uuid4(),
                              source_ids=(uuid4(), uuid4()))


def test_plan_candidates_require_sources_inside_frozen_basis_and_hash_without_generated_ids():
    page, revision = uuid4(), uuid4()
    source = CuratorSourceRef(page_id=page, revision_id=revision, revision_number=4)
    action = CurationActionCandidate(action_id=uuid4(), action_type="rename_node", target_id=page,
                                     operation={"title": "New"}, target_basis={"title": "Old"},
                                     sources=(source,))
    plan = CurationPlanCandidate(plan_id=uuid4(), summary="Rename a page", scope_basis=(source,), actions=(action,))
    replay = plan.model_copy(update={"plan_id": uuid4(), "actions": (action.model_copy(update={"action_id": uuid4()}),)})
    assert plan.durable_descriptor() == replay.durable_descriptor()
    assert plan.basis_fingerprint == replay.basis_fingerprint
    with pytest.raises(ValidationError):
        CurationPlanCandidate(plan_id=uuid4(), summary="Bad", scope_basis=(), actions=(action,))
