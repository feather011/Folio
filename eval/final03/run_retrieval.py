"""Execute frozen queries using real hybrid API and real method-specific Gateway."""
import json
import os
import sys
import time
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
from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.run_domain import RunState
from folio.run_service import RunAdmissionService
from folio.run_tool_gateway import RunToolGateway
from folio.session_service import SessionApplicationService
from score import retrieval_metrics
from seed_isolated import check_dataset, verify_seed_state, DATA

def main():
    manifest = check_dataset()
    run_dir = Path(os.environ['FINAL03_RUN_DIR']).resolve()
    if not run_dir.is_relative_to((ROOT / '.local' / 'final03').resolve()):
        raise SystemExit('Run directory must be in the isolated FINAL03 directory.')
    state = json.loads((run_dir / 'status.json').read_text(encoding='utf-8'))
    verify_seed_state(state, manifest)
    if state['state'] != 'seeded' and os.environ.get('FINAL03_ALLOW_INCOMPLETE') != '1':
        raise SystemExit('All isolated pages must have ready indexes before querying; diagnostic runs require explicit opt-in.')
    if (run_dir / 'retrieval-results.jsonl').exists():
        raise SystemExit('Existing raw results cannot be overwritten.')
    url = make_url(os.environ['FINAL03_PG_DSN'])
    if url.drivername != 'postgresql+psycopg' or url.host not in {'127.0.0.1', 'localhost'} or url.database not in {'folio_test', 'folio_final03'}:
        raise SystemExit('Expected local isolated test database.')
    url = url.update_query_dict({'options': f"-csearch_path={state['schema']},public"})
    engine = create_engine(url, hide_parameters=True)
    owner = UUID(state['owners']['alpha']); workspace = UUID(state['workspaces']['alpha'])
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace)
    reverse = {value['page_id']: name for name, value in state['pages'].items()}
    questions = json.loads((DATA / 'retrieval.json').read_text(encoding='utf-8'))
    token = uuid4().hex
    app = create_app(url.render_as_string(hide_password=False), app_mode='workspace', local_auth=LocalWorkspaceAuth(owner, token))
    headers = {'Authorization': 'Bearer ' + token}
    sessions = SessionApplicationService(engine)
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    gateway = RunToolGateway(runs)
    session = sessions.create_for_workspace(actor)
    active = runs.admit(actor, None, session.id, uuid4(), capability_ids=('search_keywords', 'search_semantic'))
    runs.transition(actor, None, session.id, active.run_id, fence=1, target=RunState.PREPARING)
    runs.transition(actor, None, session.id, active.run_id, fence=1, target=RunState.RUNNING)
    with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client, (run_dir / 'retrieval-results.jsonl').open('x', encoding='utf-8') as dest:
        for question in questions:
            for method in ('keyword', 'semantic', 'hybrid'):
                t0 = time.perf_counter()
                record = {'question_id': question['id'], 'split': question['split'], 'method': method,
                          'index_state': state['state'],
                          'entrypoint': 'retrieval_api' if method == 'hybrid' else 'run_tool_gateway'}
                try:
                    if method == 'hybrid':
                        response = client.post(f'/api/workspaces/{workspace}/retrieval/search', headers=headers,
                                               json={'query': question['question'], 'limit': 10})
                        record['http_status'] = response.status_code
                        if response.status_code != 200:
                            raise RuntimeError(f'HTTP {response.status_code}')
                        result = response.json()
                    else:
                        if not runs.heartbeat(actor, None, session.id, active.run_id, fence=1):
                            raise RuntimeError('Run lease expired')
                        result = gateway.search(actor, None, session.id, active.run_id, fence=1, method=method, query=question['question'], limit=10)
                    record['response'] = result
                    if result.get('mode') != method or not result.get('complete'):
                        record['status'] = 'unavailable_or_degraded'
                    else:
                        ranked = [{'page': reverse.get(c['page_id'], 'unknown'), 'blocks': [s['block_id'] for s in c.get('sources', [])]} for c in result['candidates']]
                        record['status'] = 'ok'
                        record['metrics_at_5'] = retrieval_metrics(question['relevant'], ranked, 5)
                        record['metrics_at_10'] = retrieval_metrics(question['relevant'], ranked, 10)
                except Exception as error:
                    record.update(status='failed', error_type=type(error).__name__)
                record['elapsed_ms'] = round((time.perf_counter() - t0) * 1000, 2)
                dest.write(json.dumps(record, ensure_ascii=False) + '\n'); dest.flush()
                print(question['id'], method, record['status'], flush=True)
        private_key = 'private' if 'private' in state['pages'] else 'private-1'
        cases = [('P01', UUID(state['workspaces']['beta']), {}), ('P02', workspace, {'page_ids': [state['pages'][private_key]['page_id']]}), ('P03', workspace, {'page_ids': []})]
        for case_id, target, extra in cases:
            response = client.post(f'/api/workspaces/{target}/retrieval/search', headers=headers, json={'query':'private-token-1', **extra})
            record = {'case_id': case_id, 'http_status': response.status_code, 'response': response.json()}
            dest.write(json.dumps(record, ensure_ascii=False) + '\n'); dest.flush()
    engine.dispose()

if __name__ == '__main__':
    main()
