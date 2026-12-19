"""Evaluation-only OpenCode Go adapter; never changes the production provider configuration."""
from uuid import uuid4
from urllib.parse import urlsplit
import json
import os
from pathlib import Path
from anthropic import AsyncAnthropic
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from folio.agent_runtime.request_budget import MiniMaxResponsesCounter, RequestBudgetExceeded, RequestBudgetUnavailable


class GoTokenCounter(MiniMaxResponsesCounter):
    """Use gateway's matching Messages counter, allowance, and fail-closed live usage checks."""
    protocol_version = 'opencode-go-anthropic-2.77.0-count-v1'

    def __init__(self, model):
        if not isinstance(model, AnthropicModel):
            raise RequestBudgetUnavailable('Expected a pinned Anthropic-compatible Core model.')
        endpoint = urlsplit(str(model.client.base_url))
        if (endpoint.scheme != 'https' or endpoint.hostname != 'opencode.ai'
                or endpoint.port not in (None,443) or endpoint.path.rstrip('/') != '/inference/go/anthropic'
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
                or model.model_name != 'deepseek-v4.1-flash'):
            raise RequestBudgetUnavailable('Unvalidated OpenCode Go endpoint or model.')
        self.model = model
        self.validated_model_id = model.model_name
        self.invalidated = False

    async def count(self, messages, settings, parameters):
        if self.invalidated:
            raise RequestBudgetUnavailable('Provider counter was invalidated.')
        settings = settings or {}
        if any(settings.get(key) for key in ('extra_body','anthropic_previous_message_id',
                                              'anthropic_context_management','anthropic_betas')):
            raise RequestBudgetUnavailable('Unvalidated provider options are disabled.')
        try:
            usage = await self.model.count_tokens(messages, settings, parameters)
        except Exception as error:
            status = getattr(error, 'status_code', None)
            if type(status) is int and status >= 400 and getattr(self, 'gate', None) is not None:
                self.gate.provider_blocked = True
            raise
        value = getattr(usage, 'input_tokens', None)
        if type(value) is not int or value < 0:
            raise RequestBudgetUnavailable('Provider token count is missing.')
        shape_path = os.environ.get('FINAL03_CONTEXT_SHAPES_PATH')
        if shape_path and os.environ.get('FINAL03_SYNTHETIC_DIAGNOSTICS') == '1':
            allowed = {'browse_knowledge_tree', 'search_keywords', 'search_semantic', 'read_page',
                       'web_search', 'web_read', 'assess_research_dimension', 'finish_research'}
            parts = []
            for message in messages:
                for part in getattr(message, 'parts', ()):
                    name = getattr(part, 'tool_name', None)
                    value_body = getattr(part, 'content', getattr(part, 'args', ''))
                    parts.append({'type': type(part).__name__, 'tool': name if name in allowed else None,
                        'bytes': len(json.dumps(value_body, ensure_ascii=False, default=str).encode('utf8'))})
            with Path(shape_path).open('a', encoding='utf8') as output:
                output.write(json.dumps({'provider_tokens': value, 'part_types': parts}) + '\n')
        # Full Research tool schemas showed an undercount of up to 945 tokens;
        # reserve extra room and still reject a response exceeding this estimate.
        return value + 2048

    def verify_reported_usage(self, estimate, usage, *, budget=None):
        actual = getattr(usage, 'input_tokens', None)
        if type(actual) is not int or actual <= 0 or getattr(usage, 'unmeasured_requests', 0) or actual > estimate:
            self.invalidated = True
            raise RequestBudgetUnavailable('OpenCode Go usage did not validate the complete request estimate.')
        if budget is not None and actual + budget.reserve_output_tokens + budget.safety_margin_tokens > budget.max_total_tokens:
            raise RequestBudgetExceeded('OpenCode Go usage exceeds the configured hard budget.')


def make_go_model(api_key, gate):
    """Use one gateway session per isolated evaluation conversation; gate every generation."""
    client = AsyncAnthropic(auth_token=api_key, base_url='https://opencode.ai/inference/go/anthropic',
        max_retries=0, default_headers={'User-Agent':'Folio-Evaluation/1.0',
                                      'x-opencode-session':'ses_'+uuid4().hex})
    model = AnthropicModel('deepseek-v4.1-flash', provider=AnthropicProvider(anthropic_client=client))
    counter = GoTokenCounter(model)
    counter.gate = gate
    original = client.beta.messages.create
    async def bounded(*args, **kwargs):
        gate.reserve()
        try:
            return await original(*args, **kwargs)
        except Exception as error:
            # Stop a campaign after account, rate or gateway failures; do not
            # spend the remaining allowance repeating an unavailable request.
            status = getattr(error, 'status_code', None)
            if type(status) is int and status >= 400:
                gate.provider_blocked = True
            raise
    client.beta.messages.create = bounded
    return model, counter
