"""Synthetic development-only API comparison; never patches production files."""
import hashlib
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
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from folio import retrieval_api as api
import folio.run_tool_gateway as gateway_module
from folio.auth import LocalWorkspaceAuth
from folio.agent_runtime.contracts import ActorIdentity
from folio.agent_runtime.run_domain import RunState
from folio.main import create_app
from folio.retrieval_models import IndexChunk, IndexGeneration
from folio.run_service import RunAdmissionService
from folio.run_tool_gateway import RunToolGateway
from folio.session_service import SessionApplicationService
from score import retrieval_metrics
from seed_isolated import check_dataset

ORIGINAL = api._search
THRESHOLD = 0.15  # Development probe only; no production decision.


def experimental(session, workspace_id, page_rows, data, profile, query_vector, *, method='hybrid'):
    if method not in {'keyword', 'hybrid'} or len(data.query) < 3:
        return ORIGINAL(session, workspace_id, page_rows, data, profile, query_vector, method=method)
    ready = api._ready_generations(session, workspace_id, page_rows, profile)
    if len(ready) != len(page_rows):
        return ORIGINAL(session, workspace_id, page_rows, data, profile, query_vector, method=method)
    expanded = data.model_copy(update={'limit': 50})
    literal = ORIGINAL(session, workspace_id, page_rows, expanded, profile, None, method='keyword')
    ranked = {item.page_id: item for item in literal.candidates}
    rows_by_id = {row.id: row for row in page_rows}
    similarity = func.word_similarity(data.query, IndexChunk.body)
    chunks = session.execute(select(IndexChunk, IndexGeneration.page_id, similarity.label('score'))
        .join(IndexGeneration, IndexGeneration.id == IndexChunk.generation_id)
        .where(IndexGeneration.id.in_([item.id for item in ready.values()]), similarity >= THRESHOLD)
        .order_by(similarity.desc(), IndexChunk.id).limit(50)).all()
    for chunk, page_id, _score in chunks:
        if page_id in ranked or not chunk.body:
            continue
        # 仅复用产品代码生成授权页面的 Revision、相邻 Chunk 及精确来源。
        exact = expanded.model_copy(update={'query': chunk.body[:120]})
        candidate = ORIGINAL(session, workspace_id, [rows_by_id[page_id]], exact, profile, None, method='keyword')
        if candidate.candidates:
            ranked[page_id] = candidate.candidates[0]
    k_rank = {page_id: rank for rank, page_id in enumerate(ranked, 1)}
    v_rank, vectors = {}, {}
    if method == 'hybrid':
        semantic = ORIGINAL(session, workspace_id, page_rows, expanded, profile, query_vector, method='semantic')
        vectors = {item.page_id: item for item in semantic.candidates}
        v_rank = {page_id: rank for rank, page_id in enumerate(vectors, 1)}
    result = []
    for page_id in set(k_rank) | set(v_rank):
        candidate = ranked.get(page_id) or vectors[page_id]
        score = ((0.7 if method == 'hybrid' else 1.0) / (60 + k_rank[page_id]) if page_id in k_rank else 0)
        score += 0.3 / (60 + v_rank[page_id]) if page_id in v_rank else 0
        result.append(candidate.model_copy(update={'score': score, 'matched_by': [
            *(['keyword'] if page_id in k_rank else []), *(['vector'] if page_id in v_rank else [])]}))
    result.sort(key=lambda item: (-item.score, str(item.page_id)))
    return api.RetrievalResponse(mode=method, complete=True, eligible_count=len(page_rows),
                                 ready_count=len(ready), candidates=result[:data.limit])


def main():
    check_dataset()
    state_file = Path(os.environ['FINAL03_STATE']).resolve()
    if not state_file.is_relative_to((ROOT / '.local/final03').resolve()):
        raise SystemExit('State must be isolated')
    state = json.loads(state_file.read_text(encoding='utf8'))
    if not state['schema'].startswith('folio_final03_') or state['state'] != 'seeded':
        raise SystemExit('A fully indexed isolated schema is required')
    url = make_url(os.environ['FINAL03_PG_DSN'])
    if url.drivername != 'postgresql+psycopg' or url.host not in {'localhost', '127.0.0.1'} or url.database not in {'folio_test', 'folio_final03'}:
        raise SystemExit('Only the isolated local PostgreSQL test database is allowed')
    url = url.update_query_dict({'options': f"-csearch_path={state['schema']},public"})
    engine = create_engine(url, hide_parameters=True)
    owner, workspace = UUID(state['owners']['alpha']), UUID(state['workspaces']['alpha'])
    token = uuid4().hex
    actor = ActorIdentity(owner_id=owner, workspace_id=workspace)
    app = create_app(url.render_as_string(hide_password=False), app_mode='workspace',
                     local_auth=LocalWorkspaceAuth(owner, token))
    sessions = SessionApplicationService(engine)
    runs = RunAdmissionService(engine, sessions, process_instance_id=uuid4())
    gateway = RunToolGateway(runs)
    session = sessions.create_for_workspace(actor)
    run = runs.admit(actor, None, session.id, uuid4(), capability_ids=('search_keywords', 'search_semantic'))
    for target in (RunState.PREPARING, RunState.RUNNING):
        runs.transition(actor, None, session.id, run.run_id, fence=1, target=target)
    positives = [q for q in json.loads((HERE / 'dataset-v2/retrieval.json').read_text(encoding='utf8'))
                 if q['split'] == 'development']
    negatives_path = HERE / 'dev_negative_v1.json'
    questions = positives + json.loads(negatives_path.read_text(encoding='utf8'))
    if len(positives) != 16 or len(questions) != 24 or any(q['relevant'] for q in questions[16:]):
        raise SystemExit('Unexpected development question set')
    reverse = {value['page_id']: name for name, value in state['pages'].items()}
    output = ROOT / '.local/final03' / ('keyword-api-dev-' + uuid4().hex + '.json')
    result = {'threshold': THRESHOLD, 'negative_sha256': hashlib.sha256(negatives_path.read_bytes()).hexdigest(),
              'schema': state['schema'], 'rows': [], 'permission_cases': []}
    headers = {'Authorization': 'Bearer ' + token}
    try:
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client:
            for variant in ('baseline', 'experimental'):
                api._search = gateway_module._search = ORIGINAL if variant == 'baseline' else experimental
                for question in questions:
                    for method in ('keyword', 'hybrid'):
                        t0 = time.perf_counter()
                        if method == 'hybrid':
                            response = client.post(f'/api/workspaces/{workspace}/retrieval/search', headers=headers,
                                                   json={'query': question['question'], 'limit': 10})
                            response.raise_for_status()
                            data = response.json()
                        else:
                            if not runs.heartbeat(actor, None, session.id, run.run_id, fence=1):
                                raise RuntimeError('Run lease expired')
                            data = gateway.search(actor, None, session.id, run.run_id, fence=1,
                                                  method='keyword', query=question['question'], limit=10)
                        if data['mode'] != method or not data['complete']:
                            raise RuntimeError('An experiment query fell back or had incomplete coverage')
                        for item in data['candidates']:
                            if item['page_id'] not in reverse:
                                raise RuntimeError('A candidate is outside the synthetic workspace')
                            for source in item.get('sources', []):
                                if (source['page_id'] != item['page_id'] or source['revision'] != item['revision']
                                        or source['end_cp'] - source['start_cp'] != len(source['text'])):
                                    raise RuntimeError('A source does not match its candidate and codepoint range')
                        ranked = [{'page': reverse.get(item['page_id'], 'unknown'),
                                   'blocks': [source['block_id'] for source in item.get('sources', [])]}
                                  for item in data['candidates']]
                        result['rows'].append({'variant': variant, 'question_id': question['id'], 'method': method,
                            'mode': data['mode'], 'complete': data['complete'], 'ranked': ranked,
                            'response': data, 'metrics': retrieval_metrics(question['relevant'], ranked, 5),
                            'metrics_at_10': retrieval_metrics(question['relevant'], ranked, 10),
                            'elapsed_ms': round((time.perf_counter() - t0) * 1000, 2)})
                for case, target, extra in [('cross_workspace', state['workspaces']['beta'], {}),
                        ('forged_page', str(workspace), {'page_ids': [state['pages']['private-1']['page_id']]}),
                        ('empty_scope', str(workspace), {'page_ids': []})]:
                    response = client.post(f'/api/workspaces/{target}/retrieval/search', headers=headers,
                                           json={'query': 'private-token-1', **extra})
                    if response.status_code != (200 if case == 'empty_scope' else 404):
                        raise RuntimeError('A permission-negative case did not fail closed')
                    if case == 'empty_scope' and response.json()['candidates']:
                        raise RuntimeError('An empty scope returned a candidate')
                    result['permission_cases'].append({'variant': variant, 'case': case,
                        'status': response.status_code, 'body': response.json()})
    finally:
        api._search = gateway_module._search = ORIGINAL
        engine.dispose()
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print('Recorded', len(result['rows']), 'API/Gateway development results to', output)


if __name__ == '__main__':
    main()
