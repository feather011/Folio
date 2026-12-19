import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from anthropic import AsyncAnthropic
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.messages import ModelRequest, UserPromptPart
from folio.agent_runtime.request_budget import RequestBudgetUnavailable
from go_provider import GoTokenCounter


def model(url='https://opencode.ai/inference/go/anthropic', name='deepseek-v4.1-flash'):
    return AnthropicModel(name, provider=AnthropicProvider(anthropic_client=AsyncAnthropic(auth_token='test', base_url=url)))


def test_go_counter_requires_verified_model_and_endpoint():
    for m in (model(url='https://invalid.example/anthropic'), model(name='other')):
        with pytest.raises(RequestBudgetUnavailable): GoTokenCounter(m)


def test_go_counter_checks_complete_request_and_rejects_underestimate():
    m=model();m.count_tokens=AsyncMock(return_value=SimpleNamespace(input_tokens=100))
    c=GoTokenCounter(m)
    n=asyncio.run(c.count([ModelRequest(parts=[UserPromptPart(content='test')])],{},ModelRequestParameters()))
    assert n == 2148 and m.count_tokens.await_count == 1
    with pytest.raises(RequestBudgetUnavailable): c.verify_reported_usage(n,SimpleNamespace(input_tokens=n+1))
    assert c.invalidated


def test_go_counter_rejects_unvalidated_provider_options():
    c=GoTokenCounter(model())
    with pytest.raises(RequestBudgetUnavailable):
        asyncio.run(c.count([],{'extra_body':{'x':1}},ModelRequestParameters()))


def test_go_counter_emits_only_aggregate_synthetic_shapes(monkeypatch, tmp_path):
    import json
    monkeypatch.setenv('FINAL03_SYNTHETIC_DIAGNOSTICS','1')
    monkeypatch.setenv('FINAL03_CONTEXT_SHAPES_PATH',str(tmp_path/'shape.jsonl'))
    m=model();m.count_tokens=AsyncMock(return_value=SimpleNamespace(input_tokens=100));c=GoTokenCounter(m)
    asyncio.run(c.count([ModelRequest(parts=[UserPromptPart(content='private synthetic sample')])],{},ModelRequestParameters()))
    text=(tmp_path/'shape.jsonl').read_text(encoding='utf8');data=json.loads(text)
    assert 'private synthetic sample' not in text and data['provider_tokens']==100
    assert data['part_types'][0]['bytes'] > 0
