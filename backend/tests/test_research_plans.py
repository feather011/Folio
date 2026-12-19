from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from folio.agent_runtime.research_plans import PlanStore, PlanUnavailable, ResearchPlan, classify_intent


@pytest.mark.parametrize('prompt, expected', [
    ('请先展示计划再比较两种方案', 'plan'),
    ('直接回答，比较各方案并出一份报告', 'direct'),
    ('什么是索引？', 'direct'),
    ('比较各方案的成本和可靠性并撰写研究简报', 'plan'),
    ('再仔细研究一下这些内容', 'classify'),
])
def test_intent_priority(prompt, expected):
    assert classify_intent(prompt) == expected


def test_plan_expiry_ownership_request_binding_and_non_consumption():
    now = datetime.now(UTC)
    store = PlanStore(clock=lambda: now)
    actor, workspace, session = uuid4(), uuid4(), uuid4()
    plan = ResearchPlan(goal='比较索引', dimensions=[{'id': 'main', 'objective': '成本'}])
    handle = store.put(actor, workspace, session, '原始请求', 'basis', plan, intent='plan')
    assert store.get(handle, actor, workspace, session, '原始请求').plan == plan
    for owner, prompt in [(uuid4(), '原始请求'), (actor, '别的请求')]:
        with pytest.raises(PlanUnavailable):
            store.get(handle, owner, workspace, session, prompt)
    # Reading/failed admission does not consume the plan.
    assert store.get(handle, actor, workspace, session, '原始请求').run_id is None
    now += timedelta(minutes=10)
    with pytest.raises(PlanUnavailable):
        store.get(handle, actor, workspace, session, '原始请求')
