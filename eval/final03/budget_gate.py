"""Evaluation-only conservative pre-call budget for the real DeepSeek provider."""
import json
import threading
import math
import os
from pathlib import Path

def campaign_limit() -> float:
    """显式授权才提高总额；限额统计包括先前评测，不改变单次运行预算。"""
    try:
        value = float(os.environ.get('FINAL03_TOTAL_USD', '10'))
    except ValueError as error:
        raise ValueError('Invalid campaign budget') from error
    if not math.isfinite(value) or not 0 < value <= 20:
        raise ValueError('Campaign budget exceeds approved limit')
    return value

def remaining_run_budget(root: Path, current: Path, *, total_usd: float = 10.0) -> float:
    """所有隔离评测共享费用上限；损坏账本时停止，而不是猜测剩余金额。"""
    spent = 0.0
    for path in root.rglob('model-budget.json'):
        if path.resolve() == current.resolve():
            continue
        try:
            value = json.loads(path.read_text(encoding='utf-8'))['reserved_usd']
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError('Invalid budget amount')
            spent += value
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise ValueError('Cannot verify an existing evaluation budget ledger') from error
    return max(0.0, round(total_usd - spent, 8))

class BudgetGate:
    def __init__(self, path: Path, max_requests=256, max_usd=10.0, *, model_name='deepseek-flash',
                 diagnostics_path: Path | None = None, resume=False):
        if model_name not in {'deepseek-flash', 'MiniMax-M2.7', 'deepseek-v4.1-flash'}:
            raise ValueError('The model has no verified FINAL03 budget')
        self.model_name = model_name
        self.path = path
        self.diagnostics_path = diagnostics_path
        self.lock = threading.Lock()
        self.max_requests = max_requests
        self.max_usd = max_usd
        self.reserved = 0
        # The Runtime rejects complete prompts above 24k input tokens and asks
        # DeepSeek for at most 4096 output tokens. Reserve against those real
        # hard limits at stress rates higher than the currently published peak.
        self.max_input_tokens = 24000
        self.max_output_tokens = 4096
        self.input_rate = 1.0
        self.output_rate = 3.0
        self.per_call_usd = (self.max_input_tokens * self.input_rate
                             + self.max_output_tokens * self.output_rate) / 1_000_000
        if path.exists() and not resume:
            raise FileExistsError('Refusing to reuse a model budget ledger')
        if resume:
            previous = json.loads(path.read_text(encoding='utf-8'))
            if previous.get('model') != self.model_name or previous.get('max_usd') != max_usd \
                    or previous.get('max_requests') != max_requests:
                raise ValueError('Cannot resume a different model budget')
            self.reserved = int(previous.get('requests_reserved', 0))
        self.refresh()

    def _save(self):
        self.path.write_text(json.dumps({'max_requests': self.max_requests, 'max_usd': self.max_usd,
            'requests_reserved': self.reserved, 'reserved_usd': round(self.reserved_usd, 8),
            'input_rate_per_million': self.input_rate, 'output_rate_per_million': self.output_rate,
            'runtime_input_tokens_per_call': self.max_input_tokens,
            'runtime_output_tokens_per_call': self.max_output_tokens,
            'model': self.model_name, 'pricing_source': (
                'https://api-docs.deepseek.com/quick_start/pricing' if self.model_name == 'deepseek-flash'
                else 'https://opencode.ai/console/go' if self.model_name == 'deepseek-v4.1-flash'
                else 'https://platform.minimax.cn/subscribe/token-plan')}, indent=2), encoding='utf-8')

    def _measured_and_reserved_spend(self):
        input_tokens = output_tokens = requests_with_usage = 0
        if self.diagnostics_path and self.diagnostics_path.exists():
            for line in self.diagnostics_path.read_text(encoding='utf-8').splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get('kind') != 'model_request' or row.get('event') != 'model_request_completed':
                    continue
                incoming, outgoing = row.get('provider_input_tokens'), row.get('provider_output_tokens')
                if type(incoming) is int and type(outgoing) is int and incoming >= 0 and outgoing >= 0:
                    input_tokens += incoming
                    output_tokens += outgoing
                    requests_with_usage += 1
        measured = (input_tokens * self.input_rate + output_tokens * self.output_rate) / 1_000_000
        # Every outbound call reserves before network I/O. If it has no provider
        # usage receipt, keep one full hard-envelope reservation for that call.
        unresolved = max(0, self.reserved - requests_with_usage)
        return measured + unresolved * self.per_call_usd

    def refresh(self):
        """Reconcile usage receipts; retain a max-envelope reserve for ambiguous calls."""
        with self.lock:
            self.reserved_usd = self._measured_and_reserved_spend()
            self._save()

    def has_budget_for_next(self):
        with self.lock:
            return (self.reserved < self.max_requests
                    and self._measured_and_reserved_spend() + self.per_call_usd <= self.max_usd)

    def reserve(self):
        with self.lock:
            next_count = self.reserved + 1
            spent = self._measured_and_reserved_spend()
            if next_count > self.max_requests or spent + self.per_call_usd > self.max_usd:
                self.reserved_usd = spent
                self._save()
                raise RuntimeError('FINAL03 model request or cost budget exhausted')
            # Reserve before sending: connection failures and ambiguous responses
            # still consume budget, so retries cannot exceed the cap.
            self.reserved = next_count
            self.reserved_usd = spent + self.per_call_usd
            self._save()

def install_provider_gate(model, gate):
    """Gate only the outbound create call; retain the model/counter identity."""
    if model.model_name != gate.model_name:
        raise ValueError('FINAL03 budget must match its verified model')
    responses = model.client.responses
    original = responses.create
    async def guarded(*args, **kwargs):
        gate.reserve()
        return await original(*args, **kwargs)
    responses.create = guarded
