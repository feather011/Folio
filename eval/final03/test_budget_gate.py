import json
import tempfile
import unittest
from pathlib import Path
from budget_gate import BudgetGate, install_provider_gate
import pytest

def test_campaign_limit_requires_explicit_bounded_approval(monkeypatch):
    from budget_gate import campaign_limit
    monkeypatch.delenv('FINAL03_TOTAL_USD', raising=False)
    assert campaign_limit() == 10
    monkeypatch.setenv('FINAL03_TOTAL_USD', '15')
    assert campaign_limit() == 15
    monkeypatch.setenv('FINAL03_TOTAL_USD', '20')
    assert campaign_limit() == 20
    for value in ('20.01', 'NaN', '-1', 'invalid'):
        monkeypatch.setenv('FINAL03_TOTAL_USD', value)
        with pytest.raises(ValueError):
            campaign_limit()

def test_global_budget_accounts_for_other_runs_and_rejects_bad_ledgers(tmp_path):
    import json
    import pytest
    from budget_gate import remaining_run_budget
    (tmp_path / 'old').mkdir()
    (tmp_path / 'old' / 'model-budget.json').write_text(json.dumps({'reserved_usd': 2.5}))
    own = tmp_path / 'new' / 'model-budget.json'
    assert remaining_run_budget(tmp_path, own, total_usd=10) == 7.5
    (tmp_path / 'old' / 'model-budget.json').write_text('{invalid')
    with pytest.raises(ValueError):
        remaining_run_budget(tmp_path, own, total_usd=10)


def test_minimax_gate_keeps_distinct_model_identity_and_shared_cap(tmp_path):
    import json
    from types import SimpleNamespace
    path = tmp_path / 'model-budget.json'
    gate = BudgetGate(path, model_name='MiniMax-M2.7', max_usd=0.1)
    model = SimpleNamespace(model_name='MiniMax-M2.7', client=SimpleNamespace(
        responses=SimpleNamespace(create=lambda **_kwargs: None)))
    install_provider_gate(model, gate)
    assert json.loads(path.read_text())['model'] == 'MiniMax-M2.7'
    gate.reserve()
    assert gate.reserved == 1 and gate.reserved_usd <= 0.1

class BudgetGateTest(unittest.TestCase):
    def test_reserves_runtime_hard_envelope_not_a_96k_token_surrogate(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = BudgetGate(Path(tmp) / 'ledger.json')
            self.assertEqual(gate.max_input_tokens, 24000)
            self.assertEqual(gate.max_output_tokens, 4096)
            self.assertLessEqual(gate.per_call_usd, 0.04)

    def test_resume_reconciles_previous_calls_from_sanitized_provider_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / 'ledger.json'
            diagnostics = root / 'diagnostics.jsonl'
            gate = BudgetGate(ledger, max_requests=256, max_usd=10)
            gate.reserve()
            diagnostics.write_text('\n'.join([
                json.dumps({'kind': 'model_request', 'event': 'model_request_started'}),
                json.dumps({'kind': 'model_request', 'event': 'model_request_completed',
                            'provider_input_tokens': 10000, 'provider_output_tokens': 1000}),
            ]) + '\n')
            resumed = BudgetGate(ledger, max_requests=256, max_usd=10,
                                 diagnostics_path=diagnostics, resume=True)
            expected = (10000 * resumed.input_rate + 1000 * resumed.output_rate) / 1_000_000
            self.assertEqual(resumed.reserved, 1)
            self.assertAlmostEqual(resumed.reserved_usd, expected)
            resumed.reserve()
            self.assertEqual(resumed.reserved, 2)
            self.assertAlmostEqual(resumed.reserved_usd, expected + resumed.per_call_usd)

    def test_missing_usage_receipt_keeps_full_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / 'ledger.json'
            diagnostics = root / 'diagnostics.jsonl'
            gate = BudgetGate(ledger, max_requests=256, max_usd=10)
            gate.reserve()
            diagnostics.write_text(json.dumps({
                'kind': 'model_request', 'event': 'model_request_started',
            }) + '\n')
            resumed = BudgetGate(ledger, max_requests=256, max_usd=10,
                                 diagnostics_path=diagnostics, resume=True)
            self.assertEqual(resumed.reserved, 1)
            self.assertAlmostEqual(resumed.reserved_usd, resumed.per_call_usd)

    def test_reserves_before_request_and_stops_at_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.json'
            gate = BudgetGate(path, max_requests=1)
            gate.reserve()
            self.assertEqual(json.loads(path.read_text())['requests_reserved'], 1)
            with self.assertRaises(RuntimeError):
                gate.reserve()
            self.assertEqual(json.loads(path.read_text())['requests_reserved'], 1)

    def test_existing_ledger_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.json'
            BudgetGate(path)
            with self.assertRaises(FileExistsError):
                BudgetGate(path)

    def test_gate_wraps_outbound_call_without_replacing_model(self):
        import asyncio
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            gate = BudgetGate(Path(tmp) / 'ledger.json', max_requests=1)
            called = []
            async def create(**kwargs):
                called.append(kwargs)
                return 'ok'
            response_api = SimpleNamespace(create=create)
            model = SimpleNamespace(model_name='deepseek-flash', client=SimpleNamespace(responses=response_api))
            install_provider_gate(model, gate)
            self.assertEqual(asyncio.run(model.client.responses.create(test=1)), 'ok')
            with self.assertRaises(RuntimeError):
                asyncio.run(model.client.responses.create(test=2))
            self.assertEqual(called, [{'test': 1}])

if __name__ == '__main__':
    unittest.main()


def test_opencode_deepseek_gate_records_actual_model_and_does_not_increase_cap(tmp_path):
    import pytest
    gate = BudgetGate(tmp_path / 'budget.json', max_requests=1, max_usd=0.1,
                      model_name='deepseek-v4.1-flash')
    gate.reserve()
    data = json.loads((tmp_path / 'budget.json').read_text(encoding='utf-8'))
    assert data['model'] == 'deepseek-v4.1-flash' and data['requests_reserved'] == 1
    with pytest.raises(RuntimeError):
        gate.reserve()
