"""Run natural-language tasks via the real ASGI Run API and a real provider."""
import json
import os
import sys
import time
from traceback import extract_tb
from pathlib import Path
from uuid import UUID, uuid4

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from folio.auth import LocalWorkspaceAuth
from folio.main import create_app
from folio.agent_runtime.runtime_service import AgentRuntimeService
from budget_gate import BudgetGate, campaign_limit, install_provider_gate, remaining_run_budget
from seed_isolated import check_dataset, verify_seed_state, DATA

TARGETS = {'E01': 'p-agent', 'E02': 'p-options', 'E03': 'p-duplicates', 'E04': 'p-duplicates', 'E07': 'p-options'}

def safe_exception(error):
    """只记录异常类型和代码位置，不保存异常消息、局部变量或输入内容。"""
    return {'error_type': type(error).__name__, 'frames': [
        {'file': Path(frame.filename).name, 'line': frame.lineno, 'function': frame.name}
        for frame in extract_tb(error.__traceback__)[-8:]
    ]}

def recover_plan_choice(client, session_url, headers, payload, preview):
    """模拟用户在计划准备失败后显式选择直接执行，并保留该降级事实。"""
    if preview.get('decision') != 'choose' or preview.get('handle'):
        return preview
    request = {'prompt': payload['prompt'], 'preference': 'direct'}
    if payload.get('editable_target_page_id'):
        request['editable_target_page_id'] = payload['editable_target_page_id']
    response = client.post(f'{session_url}/runs/research/prepare', headers=headers, json=request)
    response.raise_for_status()
    prepared = response.json()
    if prepared.get('decision') != 'direct' or not prepared.get('handle'):
        raise ValueError('Direct fallback did not return a usable plan handle')
    return prepared

def main():
    manifest = check_dataset()
    run_dir = Path(os.environ['FINAL03_RUN_DIR']).resolve()
    if not run_dir.is_relative_to((ROOT / '.local' / 'final03').resolve()):
        raise SystemExit('Run directory must be isolated.')
    state = json.loads((run_dir / 'status.json').read_text(encoding='utf-8'))
    verify_seed_state(state, manifest)
    if state['state'] != 'seeded' and os.environ.get('FINAL03_ALLOW_INCOMPLETE') != '1':
        raise SystemExit('Index not complete; diagnostic execution requires explicit opt-in.')
    url = make_url(os.environ['FINAL03_PG_DSN'])
    if url.drivername != 'postgresql+psycopg' or url.host not in {'127.0.0.1', 'localhost'} or url.database not in {'folio_test', 'folio_final03'}:
        raise SystemExit('Expected local isolated test database.')
    provider = os.environ.get('FOLIO_RUNTIME_PROVIDER')
    model_name = os.environ.get('FOLIO_RUNTIME_MODEL')
    if (provider, model_name) not in {('deepseek', 'deepseek-flash'), ('minimax', 'MiniMax-M2.7'),
                                      ('opencode-go', 'deepseek-v4.1-flash')}:
        raise SystemExit('The provider and model must match a verified FINAL03 configuration.')
    if os.environ.get('FOLIO_RUNTIME_MAX_TOKENS') != '24000' or os.environ.get('FOLIO_RUNTIME_OUTPUT_TOKENS') != '4096':
        raise SystemExit('Runtime token configuration does not match reserved budget.')
    url = url.update_query_dict({'options': f"-csearch_path={state['schema']},public"})
    engine = create_engine(url, hide_parameters=True)
    diagnostics_path = run_dir / 'model-diagnostics.jsonl'
    os.environ['FOLIO_AGENT_DIAGNOSTICS_PATH'] = str(diagnostics_path)
    resume = os.environ.get('FINAL03_RESUME') == '1'
    ledger_path = run_dir / 'model-budget.json'
    remaining = remaining_run_budget(ROOT / '.local' / 'final03', ledger_path,
                                     total_usd=campaign_limit())
    if resume:
        prior_limit = json.loads(ledger_path.read_text(encoding='utf-8'))['max_usd']
        if prior_limit > remaining:
            raise SystemExit('Other runs consumed the shared budget; resumption is unsafe.')
        remaining = prior_limit
    gate = BudgetGate(ledger_path, max_usd=remaining, model_name=model_name,
                      diagnostics_path=diagnostics_path, resume=resume)
    if provider == 'opencode-go':
        from go_provider import make_go_model
        from folio.agent_runtime.request_budget import RequestBudget
        api_key = os.environ.get('OPENCODE_GO_API_KEY')
        if not api_key:
            raise SystemExit('OpenCode Go evaluation credential is unavailable.')
        base_model = counter = None
        runtime = AgentRuntimeService(engine, model_factory=lambda: base_model,
            counter_factory=lambda: counter, budget=RequestBudget(24000, 4096, 512))
    else:
        runtime = AgentRuntimeService.from_environment(engine)
        if not runtime.enabled:
            raise SystemExit('Real provider or tokenizer is not configured.')
        base_model = runtime.model_factory()
        # Prevent unobserved SDK-level retries from issuing additional billed calls.
        base_model.client.max_retries = 0
        install_provider_gate(base_model, gate)
    owner = UUID(state['owners']['alpha']); workspace = UUID(state['workspaces']['alpha'])
    token = uuid4().hex
    app = create_app(url.render_as_string(hide_password=False), app_mode='workspace',
                     local_auth=LocalWorkspaceAuth(owner, token), agent_runtime=runtime)
    headers = {'Authorization': 'Bearer ' + token}
    tasks = json.loads((DATA / 'agent_tasks.json').read_text(encoding='utf-8'))
    # Repeat representative cases with new Sessions. Preserve all runs separately.
    schedule = [(task, 1) for task in tasks] + [(task, 2) for task in tasks if task['id'] in {'R01', 'E01', 'C01', 'IR01', 'IE01', 'IC01'}]
    results = run_dir / 'agent-results.jsonl'
    if resume:
        if not results.exists():
            raise SystemExit('Cannot resume: no prior Agent results exist.')
        completed = {(row['task_id'], row['repetition']) for line in results.read_text(encoding='utf-8').splitlines()
                     if line.strip() and (row := json.loads(line)).get('task_id') and row.get('repetition')}
        schedule = [(task, repetition) for task, repetition in schedule
                    if (task['id'], repetition) not in completed]
    selection = os.environ.get('FINAL03_DIAGNOSTIC_TASKS')
    if selection:
        selected = set(selection.split(','))
        schedule = [(task, repeat) for task, repeat in schedule if task['id'] in selected and repeat == 1]
    with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client, results.open('a' if resume else 'x', encoding='utf-8') as dest:
        for task, repetition in schedule:
            if provider == 'opencode-go':
                # A gateway session must correspond to one evaluation conversation.
                base_model, counter = make_go_model(api_key, gate)
            before = gate.reserved; t0 = time.perf_counter()
            record = {'task_id': task['id'], 'mode': task['mode'], 'split': task['split'], 'repetition': repetition,
                      'index_state': state['state'], 'provider': provider, 'model': model_name}
            try:
                base = f'/api/workspaces/{workspace}/sessions'
                created = client.post(base, headers=headers)
                created.raise_for_status(); session = created.json(); session_id = session['id']
                changed = client.put(f'{base}/{session_id}/mode', headers=headers,
                                     json={'expected_config_version': session['config_version'], 'mode_id': task['mode']})
                changed.raise_for_status()
                payload = {'submission_id': str(uuid4()), 'prompt': task['prompt'], 'web_enabled': False}
                target = task.get('target_page') or TARGETS.get(task['id'])
                if target:
                    payload['editable_target_page_id'] = state['pages'][target]['page_id']
                response = client.post(f'{base}/{session_id}/runs/stream', headers=headers, json=payload)
                if response.status_code == 409:
                    detail = response.json().get('detail', {})
                    prep = detail.get('preparation', {}) if isinstance(detail, dict) else {}
                    if detail.get('code') == 'research_plan_required' and prep.get('decision') == 'choose':
                        prep = recover_plan_choice(client, f'{base}/{session_id}', headers, payload, prep)
                        record['preparation_fallback'] = 'explicit_direct_after_preparation_failure'
                    if detail.get('code') == 'research_plan_required' and prep.get('handle'):
                        record['plan'] = prep.get('plan')
                        payload.update(plan_handle=prep['handle'],
                                       plan_action='direct' if prep.get('decision') == 'direct' else 'confirm',
                                       plan_version=prep.get('version', 1))
                        response = client.post(f'{base}/{session_id}/runs/stream', headers=headers, json=payload)
                record['http_status'] = response.status_code
                if response.status_code == 200:
                    record['events'] = [json.loads(line) for line in response.text.splitlines() if line.strip()]
                    record['terminal'] = record['events'][-1]['type'] if record['events'] else 'empty_stream'
                    history = client.get(f'{base}/{session_id}/history', headers=headers)
                    record['history_http_status'] = history.status_code
                    if history.status_code == 200:
                        record['history'] = history.json()
                else:
                    record['error_response'] = response.json()
                    record['terminal'] = 'http_error'
            except Exception as error:
                record['terminal'] = 'harness_error'
                record.update(safe_exception(error))
            gate.refresh()
            record['provider_requests'] = gate.reserved - before
            record['elapsed_ms'] = round((time.perf_counter() - t0) * 1000, 2)
            dest.write(json.dumps(record, ensure_ascii=False) + '\n'); dest.flush()
            print(task['id'], 'repeat', repetition, record['terminal'], 'requests', record['provider_requests'], flush=True)
            if provider == 'opencode-go':
                client.portal.call(base_model.client.close)
            if getattr(gate, 'provider_blocked', False):
                print('Provider unavailable or rejected a request; remaining tasks were not run.', flush=True)
                break
            if not gate.has_budget_for_next():
                print('Model budget exhausted; remaining tasks were not run.', flush=True)
                break
    gate.refresh()
    engine.dispose()

if __name__ == '__main__':
    main()
